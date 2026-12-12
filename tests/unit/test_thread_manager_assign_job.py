from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pyload.core.managers.thread_manager import ThreadManager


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
    manager.pyload = SimpleNamespace(
        api=SimpleNamespace(is_time_download=lambda: True),
        config=SimpleNamespace(get=lambda section, option: config[section, option]),
        files=SimpleNamespace(
            get_job=lambda occupied: job, get_decrypt_job=lambda: None, job_cache={}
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
