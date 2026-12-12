import queue
from threading import Lock, RLock, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pyload.core.managers.thread_manager import ThreadManager
from pyload.core.threads import download_thread


class DownloadThread:
    def __init__(self, active=False):
        self.active = active
        self.running = True
        self.jobs = []

    def stop(self):
        self.running = False

    def put(self, job):
        self.jobs.append(job)


@pytest.fixture
def job():
    return SimpleNamespace(
        id=7,
        init_plugin=lambda: None,
        plugin=SimpleNamespace(__type__="downloader"),
        set_status=Mock(),
    )


@pytest.fixture
def manager(tmp_path, job):
    config = {
        ("general", "storage_folder"): str(tmp_path),
        ("general", "min_free_space"): 0,
    }
    manager = ThreadManager.__new__(ThreadManager)
    manager.pause = False
    manager.lock = Lock()
    manager.pyload = SimpleNamespace(
        api=SimpleNamespace(is_time_download=lambda: True),
        config=SimpleNamespace(get=lambda section, option: config[section, option]),
        files=SimpleNamespace(
            get_job=lambda occupied: job,
            get_decrypt_job=Mock(return_value=None),
            job_cache={},
            cache={job.id: job},
            lock=RLock(),
        ),
    )

    def with_threads(threads, max_downloads):
        config["download", "max_downloads"] = max_downloads
        manager.threads = threads
        return manager

    return with_threads


def test_job_goes_to_a_thread_that_keeps_running(manager, job):
    stopped, kept = DownloadThread(), DownloadThread()

    manager([stopped, kept], max_downloads=1).assign_job()

    assert stopped.running is False
    assert stopped.jobs == []
    assert kept.jobs == [job]
    job.set_status.assert_called_once_with("starting")


def test_job_waits_when_the_only_idle_thread_was_told_to_stop(manager, job):
    busy = DownloadThread(active=SimpleNamespace(has_plugin=lambda: False))
    stopped = DownloadThread()

    manager = manager([busy, stopped], max_downloads=1)
    manager.assign_job()

    assert stopped.running is False
    assert stopped.jobs == []
    assert manager.pyload.files.job_cache == {(): [job.id]}
    job.set_status.assert_not_called()


def test_job_that_was_released_in_the_meantime_is_dropped(manager, job):
    idle = DownloadThread()
    manager = manager([idle], max_downloads=1)
    manager.pyload.files.cache[job.id] = SimpleNamespace(id=job.id)

    manager.assign_job()

    assert idle.jobs == []
    assert manager.pyload.files.job_cache == {}
    job.set_status.assert_not_called()
    manager.pyload.files.get_decrypt_job.assert_not_called()


def test_job_waits_when_the_queue_was_stopped_while_it_was_prepared(manager, job):
    idle = DownloadThread()
    manager = manager([idle], max_downloads=1)
    job.init_plugin = lambda: setattr(manager, "pause", True)

    manager.assign_job()

    assert idle.jobs == []
    assert manager.pyload.files.job_cache == {(): [job.id]}
    job.set_status.assert_not_called()


@pytest.mark.parametrize("held", ["manager", "files"])
def test_job_is_started_with_the_locks_that_a_stop_and_a_skip_take(manager, job, held):
    idle = DownloadThread()
    manager = manager([idle], max_downloads=1)
    lock = manager.lock if held == "manager" else manager.pyload.files.lock
    assigning = Thread(target=manager.assign_job)

    with lock:
        assigning.start()
        assigning.join(timeout=0.2)
        started_early = list(idle.jobs)
    assigning.join()

    assert started_early == []
    assert idle.jobs == [job]


def test_thread_holds_its_job_before_it_wakes_up(job):
    thread = download_thread.DownloadThread.__new__(download_thread.DownloadThread)
    thread.queue = queue.Queue()

    thread.put(job)

    assert thread.active is job
    assert thread.queue.get_nowait() is job


def test_thread_is_idle_again_after_a_job_that_lost_its_plugin():
    thread = download_thread.DownloadThread.__new__(download_thread.DownloadThread)
    thread.queue = queue.Queue()
    thread.pyload = SimpleNamespace(files=SimpleNamespace(save=lambda: None))
    thread.m = SimpleNamespace(threads=[thread])
    held_after_the_job = []
    released = SimpleNamespace(
        has_plugin=lambda: False,
        check_if_processed=lambda: held_after_the_job.append(thread.active),
    )
    thread.put(released)
    thread.queue.put("quit")

    thread.run()

    assert held_after_the_job == [False]


def test_pause_for_a_full_disk_is_told_apart_from_a_pause_by_hand(manager, job, tmp_path):
    idle = DownloadThread()
    manager = manager([idle], max_downloads=1)
    assert manager.paused_by_free_space is False
    manager._ = str
    manager.pyload.log = Mock()
    manager.pyload.config.get = lambda section, option: {
        ("general", "storage_folder"): str(tmp_path),
        ("general", "min_free_space"): 1 << 60,
        ("download", "max_downloads"): 1,
    }[section, option]

    manager.assign_job()
    paused, by_free_space = manager.pause, manager.paused_by_free_space
    manager.pause = True

    assert idle.jobs == []
    assert (paused, by_free_space) == (True, True)
    assert manager.paused_by_free_space is False
