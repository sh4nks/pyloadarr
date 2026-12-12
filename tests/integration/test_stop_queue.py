from threading import Thread
from types import SimpleNamespace

import pytest

from pyload.core.datatypes.enums import Destination


@pytest.fixture
def package_id(pyload_core):
    package_id = pyload_core.files.add_package(
        "Zorblax Station", "Zorblax Station", Destination.QUEUE
    )
    yield package_id
    pyload_core.files.delete_package(package_id)


def running_download(core, package_id, file_name, status_after_abort):
    file_id = core.db.add_link(
        f"https://localhost/{file_name}", file_name, "DefaultPlugin", package_id
    )
    pyfile = core.files.get_file(file_id)
    pyfile.name = f"{file_name}.crypted"
    pyfile.set_status("downloading")
    pyfile.abort_download = lambda: pyfile.set_status(status_after_abort)
    return pyfile


def link_of(core, pyfile):
    link = core.api.get_file_data(pyfile.id)
    return link.name, link.status


def test_stop_queue_queues_the_running_downloads_again(
    pyload_core, monkeypatch, package_id
):
    manager = pyload_core.thread_manager
    stopped = running_download(pyload_core, package_id, "s01e01.mkv", "aborted")
    done = running_download(pyload_core, package_id, "s01e02.mkv", "finished")
    idle = running_download(pyload_core, package_id, "s01e03.mkv", "aborted")
    idle.set_status("aborted")
    threads = [
        SimpleNamespace(active=stopped),
        SimpleNamespace(active=done),
        SimpleNamespace(active=False),
        SimpleNamespace(active="quit"),
    ]
    monkeypatch.setattr(manager, "threads", threads)
    monkeypatch.setattr(manager, "pause", False)
    pyload_core.files.job_cache[()] = ["empty"]

    pyload_core.api.stop_queue()

    assert manager.pause is True
    assert pyload_core.files.job_cache == {}
    assert link_of(pyload_core, stopped) == ("s01e01.mkv.crypted", 3)
    assert link_of(pyload_core, done) == ("s01e02.mkv.crypted", 0)
    assert link_of(pyload_core, idle) == ("s01e03.mkv.crypted", 9)


def test_stop_queue_waits_for_a_job_that_is_being_started(pyload_core, monkeypatch):
    manager = pyload_core.thread_manager
    monkeypatch.setattr(manager, "threads", [])
    monkeypatch.setattr(manager, "pause", False)
    stopping = Thread(target=pyload_core.api.stop_queue)

    with manager.lock:
        stopping.start()
        stopping.join(timeout=0.2)
        paused_early = manager.pause
    stopping.join()

    assert paused_early is False
    assert manager.pause is True


def test_stop_queue_keeps_the_full_disk_as_the_reason_of_the_pause(
    pyload_core, monkeypatch
):
    manager = pyload_core.thread_manager
    monkeypatch.setattr(manager, "threads", [])
    monkeypatch.setattr(manager, "pause", True)
    monkeypatch.setattr(manager, "paused_by_free_space", True)

    pyload_core.api.stop_queue()

    assert manager.paused_by_free_space is True
