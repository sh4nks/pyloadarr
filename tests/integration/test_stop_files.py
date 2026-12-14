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


def test_stop_ends_a_download_that_started_while_the_others_were_stopped(
    pyload_core, add_link, monkeypatch
):
    file_id = add_link("s01e01.mkv")
    pyfile = pyload_core.files.get_file(file_id)
    thread = SimpleNamespace(active=False)
    monkeypatch.setattr(pyload_core.thread_manager, "threads", [thread])
    stop_downloads = pyload_core.api.stop_downloads
    stopped = []

    def start_the_link_first(file_ids):
        stopped.append(file_ids)
        if len(stopped) == 1:
            pyfile.set_status("downloading")
            thread.active = pyfile
        else:
            stop_downloads(file_ids)

    def abort_download():
        pyfile.error = "ended by its worker"
        pyfile.set_status("aborted")
        thread.active = False

    monkeypatch.setattr(pyload_core.api, "stop_downloads", start_the_link_first)
    pyfile.abort_download = abort_download

    pyload_core.api.stop_files([file_id])
    pyfile.release()

    assert stopped == [[file_id], [file_id]]
    assert link_of(pyload_core, file_id) == ("s01e01.mkv", 9, "ended by its worker")


def test_restart_failed_leaves_a_stopped_link_stopped(pyload_core, add_link):
    failed = add_link("s01e01.mkv", "failed", "404")
    stopped = add_link("s01e02.mkv", "aborted")

    pyload_core.api.restart_failed()

    assert link_of(pyload_core, failed) == ("s01e01.mkv", 3, "")
    assert link_of(pyload_core, stopped) == ("s01e02.mkv", 9, "")
