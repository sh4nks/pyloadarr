from types import SimpleNamespace

import pytest

from pyload.core.datatypes.enums import Destination


@pytest.fixture
def add_link(pyload_core):
    package_id = pyload_core.files.add_package(
        "Zorblax Station", "Zorblax Station", Destination.QUEUE
    )

    def add(file_name, status="queued", error=""):
        file_id = pyload_core.db.add_link(
            f"https://localhost/{file_name}", file_name, "DefaultPlugin", package_id
        )
        pyfile = pyload_core.files.get_file(file_id)
        pyfile.error = error
        pyfile.set_status(status)
        pyfile.release()
        return file_id

    yield add
    pyload_core.files.delete_package(package_id)


def link_of(core, file_id):
    link = core.api.get_file_data(file_id)
    return link.name, link.status, link.error


def test_stop_holds_the_unfinished_links_and_leaves_the_others(pyload_core, add_link):
    queued = add_link("s01e01.mkv")
    without_worker = add_link("s01e02.mkv", "downloading")
    failed = add_link("s01e03.mkv", "failed", "404")
    offline = add_link("s01e04.mkv", "offline")
    skipped = add_link("s01e05.mkv", "skipped")
    finished = add_link("s01e06.mkv", "finished")
    untouched = add_link("s01e07.mkv")

    pyload_core.api.stop_files(
        [queued, without_worker, failed, offline, skipped, finished, 999999]
    )

    assert link_of(pyload_core, queued) == ("s01e01.mkv", 9, "")
    assert link_of(pyload_core, without_worker) == ("s01e02.mkv", 9, "")
    assert link_of(pyload_core, failed) == ("s01e03.mkv", 8, "404")
    assert link_of(pyload_core, offline) == ("s01e04.mkv", 1, "")
    assert link_of(pyload_core, skipped) == ("s01e05.mkv", 4, "")
    assert link_of(pyload_core, finished) == ("s01e06.mkv", 0, "")
    assert link_of(pyload_core, untouched) == ("s01e07.mkv", 3, "")


def test_stopped_link_is_not_offered_as_a_job(pyload_core, add_link):
    file_id = add_link("s01e01.mkv")
    pyload_core.files.job_cache[()] = [file_id]

    pyload_core.api.stop_files([file_id])

    assert pyload_core.files.job_cache == {}
    assert file_id not in pyload_core.files.cache
    assert file_id not in pyload_core.db.get_job(())


@pytest.fixture
def in_work(pyload_core, monkeypatch):
    threads = []
    monkeypatch.setattr(pyload_core.thread_manager, "threads", threads)
    held = []
    aborted = []

    def hold(file_id):
        pyfile = pyload_core.files.get_file(file_id)
        thread = SimpleNamespace(active=pyfile)

        def abort_download():
            aborted.append(file_id)
            pyfile.set_status("aborted")
            threads.remove(thread)

        pyfile.abort_download = abort_download
        threads.append(thread)
        held.append(pyfile)

    yield hold, aborted
    for pyfile in held:
        pyfile.release()


def test_stop_marks_the_links_that_wait_first_and_ends_one_that_started_all_the_same(
    pyload_core, add_link, in_work, monkeypatch
):
    hold, aborted = in_work
    downloading = add_link("s01e01.mkv", "downloading")
    handed_out = add_link("s01e02.mkv")
    hold(downloading)
    stop_downloads = pyload_core.api.stop_downloads
    status_at_the_first_abort = []

    def start_the_job_that_was_handed_out(file_ids):
        if not status_at_the_first_abort:
            status_at_the_first_abort.append(link_of(pyload_core, handed_out)[1])
            pyload_core.files.get_file(handed_out).set_status("downloading")
            hold(handed_out)
        stop_downloads(file_ids)

    monkeypatch.setattr(
        pyload_core.api, "stop_downloads", start_the_job_that_was_handed_out
    )

    pyload_core.api.stop_files([downloading, handed_out])

    assert status_at_the_first_abort == [9]
    assert aborted == [downloading, handed_out]


def test_stop_does_not_wait_for_a_link_that_is_extracted(pyload_core, add_link, in_work):
    hold, aborted = in_work
    processing = add_link("s01e01.rar", "processing")
    finished = add_link("s01e02.rar", "finished")
    hold(processing)
    hold(finished)

    pyload_core.api.stop_files([processing, finished])

    assert aborted == []
    assert link_of(pyload_core, processing) == ("s01e01.rar", 13, "")
    assert link_of(pyload_core, finished) == ("s01e02.rar", 0, "")


def test_restart_failed_leaves_a_stopped_link_stopped(pyload_core, add_link):
    failed = add_link("s01e01.mkv", "failed", "404")
    stopped = add_link("s01e02.mkv", "aborted")

    pyload_core.api.restart_failed()

    assert link_of(pyload_core, failed) == ("s01e01.mkv", 3, "")
    assert link_of(pyload_core, stopped) == ("s01e02.mkv", 9, "")
