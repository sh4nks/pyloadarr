import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pycurl
import pytest

from pyload.core.network.exceptions import Abort, Fail
from pyload.plugins.downloaders.MegaCoNz import MegaChunkedDownload

CHUNK_SIZE = 1024 * 1024
CONTENT = b"".join(
    position.to_bytes(4, "big") for position in range(3 * CHUNK_SIZE // 4)
)


class FakeBrowser:
    bucket = None
    cj = None

    def __init__(self, bucket=None, options=None):
        self.options = options or {}
        self.dl = None

    def http_download(self, url, filename, **kwargs):
        first, last = map(int, url.rsplit("/", 1)[1].split("-"))
        Path(f"{filename}.chunk0").unlink(missing_ok=True)
        Path(filename).write_bytes(CONTENT[first : last + 1])


def browser_with_troubles(troubles_of_chunks):
    class Browser(FakeBrowser):
        left = {first: list(troubles) for first, troubles in troubles_of_chunks.items()}
        asked = []

        def http_download(self, url, filename, **kwargs):
            first_byte = int(url.rsplit("/", 1)[1].split("-")[0])
            self.asked.append(first_byte)
            troubles = self.left.get(first_byte)
            trouble = troubles.pop(0) if troubles else None
            if trouble == "short":
                Path(filename).write_bytes(CONTENT[first_byte : first_byte + 100])
            elif trouble == "broken":
                Path(f"{filename}.chunk0").write_bytes(b"half")
                raise pycurl.error(pycurl.E_PARTIAL_FILE, "transfer closed")
            else:
                super().http_download(url, filename)

    return Browser()


class BrowserInAChunk(FakeBrowser):
    started = threading.Semaphore(0)

    def http_download(self, url, filename, **kwargs):
        self.dl = SimpleNamespace(abort=False, arrived=0, speed=0)
        self.started.release()
        chunk_ends = time.monotonic() + 5
        while not self.dl.abort:
            if time.monotonic() > chunk_ends:
                return super().http_download(url, filename)
            time.sleep(0.01)
        raise Abort


def start_thread(function, *args, **kwargs):
    thread = threading.Thread(target=function, args=args, kwargs=kwargs, daemon=True)
    thread.start()
    return thread


def chunked_download(tmp_path, browser, chunks, workers=3):
    plugin = SimpleNamespace(
        CHUNK_METADATA_SUFFIX=".mega_chunks",
        chunk_limit=-1,
        pyload=SimpleNamespace(
            adm=SimpleNamespace(start_thread=start_thread),
            config=SimpleNamespace(get=lambda section, option: workers),
        ),
        req=browser,
        pyfile=SimpleNamespace(
            abort=False,
            set_status=Mock(),
            set_custom_status=Mock(),
            set_progress=Mock(),
        ),
        log_info=Mock(),
        log_debug=Mock(),
        log_warning=Mock(),
        log_error=Mock(),
        fail=Mock(side_effect=Fail),
    )
    return MegaChunkedDownload(
        plugin,
        "https://localhost/made-up",
        str(tmp_path / "made.up.s01e01.mkv.crypted"),
        file_size=chunks * CHUNK_SIZE,
        chunk_size_mb=1,
    )


def test_every_chunk_is_downloaded(tmp_path):
    download = chunked_download(tmp_path, FakeBrowser(), chunks=3)

    assert sorted(download.run()) == [0, 1, 2]


def test_abort_reaches_the_workers_in_the_middle_of_a_chunk(tmp_path):
    download = chunked_download(tmp_path, BrowserInAChunk(), chunks=5)
    outcome = []

    def run():
        try:
            outcome.append(download.run())
        except Abort:
            outcome.append("aborted")

    plugin_thread = threading.Thread(target=run, daemon=True)
    plugin_thread.start()
    for _ in range(3):
        assert BrowserInAChunk.started.acquire(timeout=2)

    download.plugin.pyfile.abort = True
    plugin_thread.join(2)

    assert outcome == ["aborted"]


def test_chunk_that_was_half_loaded_is_whole_after_the_download_goes_on(tmp_path):
    download = chunked_download(tmp_path, FakeBrowser(), chunks=3)
    Path(f"{download.filename}.chunk1.chunk0").write_bytes(
        CONTENT[CHUNK_SIZE : CHUNK_SIZE + 100]
    )

    download.run()
    download.merge_chunks()

    assert Path(download.filename).read_bytes() == CONTENT


@pytest.mark.parametrize("trouble", ["short", "broken"])
def test_chunk_in_trouble_is_loaded_again(tmp_path, trouble):
    browser = browser_with_troubles({0: [trouble] * 2, CHUNK_SIZE: [trouble] * 2})
    download = chunked_download(tmp_path, browser, chunks=3)

    download.run()
    download.merge_chunks()

    assert Path(download.filename).read_bytes() == CONTENT
    assert sorted(browser.asked) == [0] * 3 + [CHUNK_SIZE] * 3 + [2 * CHUNK_SIZE]


@pytest.mark.parametrize(
    ("trouble", "failure"), [("short", Fail), ("broken", pycurl.error)]
)
def test_chunk_is_given_up_after_three_tries_and_the_whole_ones_are_kept(
    tmp_path, trouble, failure
):
    browser = browser_with_troubles({CHUNK_SIZE: [trouble] * 5})
    download = chunked_download(tmp_path, browser, chunks=3, workers=1)

    with pytest.raises(failure):
        download.run()

    assert browser.asked.count(CHUNK_SIZE) == 3
    assert sorted(download.load_chunk_metadata()["chunks_downloaded"]) == [0, 2]


def test_merged_file_of_the_wrong_size_fails_and_leaves_nothing_behind(tmp_path):
    download = chunked_download(tmp_path, FakeBrowser(), chunks=3)
    download.run()
    Path(f"{download.filename}.chunk1").write_bytes(b"changed on disk")

    with pytest.raises(Fail):
        download.merge_chunks()

    assert list(tmp_path.iterdir()) == []
