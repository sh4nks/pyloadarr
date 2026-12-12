import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from pyload.core.network.exceptions import Abort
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
        Path(filename).write_bytes(b"chunk")


class BrowserWithContent(FakeBrowser):
    def http_download(self, url, filename, **kwargs):
        first, last = map(int, url.rsplit("/", 1)[1].split("-"))
        Path(f"{filename}.chunk0").unlink(missing_ok=True)
        Path(filename).write_bytes(CONTENT[first : last + 1])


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


def chunked_download(tmp_path, browser, chunks):
    plugin = SimpleNamespace(
        CHUNK_METADATA_SUFFIX=".mega_chunks",
        chunk_limit=-1,
        pyload=SimpleNamespace(
            adm=SimpleNamespace(start_thread=start_thread),
            config=SimpleNamespace(get=lambda section, option: 3),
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
    )
    return MegaChunkedDownload(
        plugin,
        "https://localhost/made-up",
        str(tmp_path / "made.up.s01e01.mkv.crypted"),
        file_size=chunks * CHUNK_SIZE,
        chunk_size_mb=1,
    )


def test_every_chunk_is_downloaded(tmp_path):
    download = chunked_download(tmp_path, FakeBrowser(), chunks=5)

    assert sorted(download.run()) == [0, 1, 2, 3, 4]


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
    download = chunked_download(tmp_path, BrowserWithContent(), chunks=3)
    Path(f"{download.filename}.chunk1.chunk0").write_bytes(
        CONTENT[CHUNK_SIZE : CHUNK_SIZE + 100]
    )

    download.run()
    download.merge_chunks()

    assert Path(download.filename).read_bytes() == CONTENT
