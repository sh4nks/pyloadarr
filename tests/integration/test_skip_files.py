import os
from threading import Thread
from types import SimpleNamespace

import pytest

from pyload.core.datatypes.enums import Destination


@pytest.fixture
def add_package(pyload_core):
    package_ids = []

    def add(destination=Destination.QUEUE):
        package_ids.append(
            pyload_core.files.add_package("Zorblax Station", "Zorblax Station", destination)
        )
        return package_ids[-1]

    yield add
    for package_id in package_ids:
        pyload_core.files.delete_package(package_id)


@pytest.fixture
def finished_packages(pyload_core, monkeypatch):
    finished = []
    monkeypatch.setattr(
        pyload_core.addon_manager,
        "package_finished",
        lambda pypack: finished.append(pypack.id),
    )
    return finished


@pytest.fixture
def write_files(pyload_core):
    written = []

    def write(names):
        folder = os.path.join(
            pyload_core.config.get("general", "storage_folder"), "Zorblax Station"
        )
        os.makedirs(folder, exist_ok=True)
        paths = [os.path.join(folder, name) for name in names]
        for path in paths:
            with open(path, mode="wb") as fp:
                fp.write(b"partial")
        written.extend(paths)
        return paths

    yield write
    for path in written:
        if os.path.exists(path):
            os.remove(path)


def add_link(core, package_id, file_name, status="queued", error=""):
    file_id = core.db.add_link(
        f"https://localhost/{file_name}", file_name, "DefaultPlugin", package_id
    )
    pyfile = core.files.get_file(file_id)
    pyfile.error = error
    pyfile.set_status(status)
    pyfile.release()
    return file_id


def free_for_another_thread(lock):
    taken = []

    def take():
        taken.append(lock.acquire(blocking=False))
        if taken[0]:
            lock.release()

    thread = Thread(target=take)
    thread.start()
    thread.join()
    return taken[0]


def link_of(core, file_id):
    link = core.api.get_file_data(file_id)
    return link.name, link.status, link.error


def test_skip_marks_unfinished_links_as_skipped(pyload_core, add_package):
    package_id = add_package()
    queued = add_link(pyload_core, package_id, "s01e01.mkv")
    failed = add_link(pyload_core, package_id, "s01e02.mkv", "failed", "404")
    finished = add_link(pyload_core, package_id, "s01e03.mkv", "finished")
    untouched = add_link(pyload_core, package_id, "s01e04.mkv")

    pyload_core.api.skip_files([queued, failed, finished, 999999])

    assert link_of(pyload_core, queued) == ("s01e01.mkv", 4, "")
    assert link_of(pyload_core, failed) == ("s01e02.mkv", 4, "")
    assert link_of(pyload_core, finished) == ("s01e03.mkv", 0, "")
    assert link_of(pyload_core, untouched) == ("s01e04.mkv", 3, "")


def test_skipped_link_is_not_offered_as_a_job(pyload_core, add_package):
    file_id = add_link(pyload_core, add_package(), "s01e01.mkv")
    pyload_core.files.job_cache[()] = [file_id]

    pyload_core.api.skip_files([file_id])

    assert pyload_core.files.job_cache == {}
    assert file_id not in pyload_core.db.get_job(())


def test_skip_stops_a_running_download_first(pyload_core, add_package):
    file_id = add_link(pyload_core, add_package(), "s01e01.mkv", "downloading")
    pyfile = pyload_core.files.get_file(file_id)
    status_at_abort = []
    pyfile.abort_download = lambda: status_at_abort.append(pyfile.status)

    pyload_core.api.skip_files([file_id])
    pyfile.release()

    assert status_at_abort == [12]
    assert link_of(pyload_core, file_id) == ("s01e01.mkv", 4, "")


def test_skip_stops_a_download_that_started_after_the_downloads_were_stopped(
    pyload_core, add_package, monkeypatch
):
    file_id = add_link(pyload_core, add_package(), "s01e01.mkv")
    pyfile = pyload_core.files.get_file(file_id)
    thread = SimpleNamespace(active=False)
    monkeypatch.setattr(pyload_core.thread_manager, "threads", [thread])
    stop_downloads = pyload_core.api.stop_downloads
    stopped = []
    file_manager_was_free = []

    def start_the_link_first(file_ids):
        stopped.append(file_ids)
        if len(stopped) == 1:
            pyfile.set_status("starting")
            thread.active = pyfile
        else:
            stop_downloads(file_ids)

    def abort_download():
        file_manager_was_free.append(free_for_another_thread(pyload_core.files.lock))
        pyfile.set_status("aborted")
        thread.active = False

    monkeypatch.setattr(pyload_core.api, "stop_downloads", start_the_link_first)
    pyfile.abort_download = abort_download

    pyload_core.api.skip_files([file_id])
    pyfile.release()

    assert stopped == [[file_id], [file_id]]
    assert file_manager_was_free == [True]
    assert link_of(pyload_core, file_id) == ("s01e01.mkv", 4, "")


def test_skip_marks_the_other_links_while_one_is_still_in_work(
    pyload_core, add_package, monkeypatch
):
    package_id = add_package()
    in_work = add_link(pyload_core, package_id, "s01e01.mkv", "downloading")
    queued = add_link(pyload_core, package_id, "s01e02.mkv")
    pyfile = pyload_core.files.get_file(in_work)
    monkeypatch.setattr(
        pyload_core.thread_manager, "threads", [SimpleNamespace(active=pyfile)]
    )

    skipped, left = pyload_core.files.skip_files([in_work, queued])
    pyfile.release()

    assert ([link.id for link in skipped], left) == ([queued], [in_work])
    assert link_of(pyload_core, in_work)[1] == 12
    assert link_of(pyload_core, queued)[1] == 4


def test_restart_turns_a_skipped_link_on_again(pyload_core, add_package):
    file_id = add_link(pyload_core, add_package(), "s01e01.mkv")

    pyload_core.api.skip_files([file_id])
    pyload_core.api.restart_files([file_id])

    assert link_of(pyload_core, file_id)[1] == 3
    assert file_id in pyload_core.db.get_job(())


def test_unskip_queues_a_skipped_link_under_its_name(pyload_core, add_package):
    package_id = add_package(Destination.COLLECTOR)
    skipped = add_link(pyload_core, package_id, "s01e01.mkv")
    failed = add_link(pyload_core, package_id, "s01e02.mkv", "failed", "404")
    pyload_core.api.skip_files([skipped])

    pyload_core.api.unskip_files([skipped, failed])

    assert link_of(pyload_core, skipped) == ("s01e01.mkv", 3, "")
    assert link_of(pyload_core, failed) == ("s01e02.mkv", 8, "404")


def test_package_finishes_again_after_a_skipped_link_is_unskipped(
    pyload_core, add_package, finished_packages
):
    package_id = add_package()
    add_link(pyload_core, package_id, "s01e01.mkv", "finished")
    file_id = add_link(pyload_core, package_id, "s01e02.mkv")
    pyload_core.api.skip_files([file_id])

    pyload_core.api.unskip_files([file_id])
    pyfile = pyload_core.files.get_file(file_id)
    pyfile.set_status("finished")
    pyload_core.files.check_package_finished(pyfile)
    pyfile.release()

    assert finished_packages == [package_id, package_id]


def test_package_finishes_when_its_last_open_link_is_skipped(
    pyload_core, add_package, finished_packages
):
    package_id = add_package()
    add_link(pyload_core, package_id, "s01e01.mkv", "finished")
    second = add_link(pyload_core, package_id, "s01e02.mkv", "failed")
    third = add_link(pyload_core, package_id, "s01e03.mkv")

    pyload_core.api.skip_files([second])
    assert finished_packages == []

    pyload_core.api.skip_files([third])
    assert finished_packages == [package_id]


def test_collected_package_does_not_finish_by_skipping(
    pyload_core, add_package, finished_packages
):
    package_id = add_package(Destination.COLLECTOR)
    file_id = add_link(pyload_core, package_id, "s01e01.mkv")

    pyload_core.api.skip_files([file_id])

    assert link_of(pyload_core, file_id)[1] == 4
    assert finished_packages == []


def test_skip_removes_what_the_link_loaded(pyload_core, add_package, write_files):
    package_id = add_package()
    add_link(pyload_core, package_id, "s01e01.mkv", "aborted")
    stopped = add_link(pyload_core, package_id, "s01e02.mkv.crypted", "aborted")
    loaded = write_files(
        [
            "s01e02.mkv.crypted.chunk0",
            "s01e02.mkv.crypted.chunk1.chunk0",
            "s01e02.mkv.crypted.mega_chunks",
        ]
    )
    kept = write_files(["s01e01.mkv.chunk0", "s01e01.mkv.chunks", "s01e02.mkv"])

    pyload_core.api.skip_files([stopped])

    assert [path for path in loaded if os.path.exists(path)] == []
    assert [path for path in kept if not os.path.exists(path)] == []


def test_skip_keeps_what_another_link_loads_under_the_same_name(
    pyload_core, add_package, write_files
):
    package_id = add_package()
    mirror = add_link(pyload_core, package_id, "s01e01.mkv", "aborted")
    add_link(pyload_core, package_id, "s01e01.mkv")
    loaded = write_files(["s01e01.mkv.chunk0", "s01e01.mkv.chunks"])

    pyload_core.api.skip_files([mirror])

    assert [path for path in loaded if not os.path.exists(path)] == []


def test_package_finishes_again_after_a_skipped_link_is_restarted(
    pyload_core, add_package, finished_packages
):
    package_id = add_package()
    add_link(pyload_core, package_id, "s01e01.mkv", "finished")
    file_id = add_link(pyload_core, package_id, "s01e02.mkv")
    pyload_core.api.skip_files([file_id])

    pyload_core.api.restart_files([file_id])
    pyfile = pyload_core.files.get_file(file_id)
    pyfile.set_status("finished")
    pyload_core.files.check_package_finished(pyfile)
    pyfile.release()

    assert finished_packages == [package_id, package_id]


def test_skip_of_every_link_with_a_name_removes_what_they_loaded(
    pyload_core, add_package, write_files
):
    package_id = add_package()
    mirror = add_link(pyload_core, package_id, "s01e01.mkv", "aborted")
    other_mirror = add_link(pyload_core, package_id, "s01e01.mkv")
    add_link(pyload_core, package_id, "s01e02.mkv", "aborted")
    loaded = write_files(["s01e01.mkv.chunk0", "s01e01.mkv.chunks"])
    kept = write_files(["s01e02.mkv.chunk0"])

    pyload_core.api.skip_files([mirror, other_mirror])

    assert [path for path in loaded if os.path.exists(path)] == []
    assert [path for path in kept if not os.path.exists(path)] == []


def test_skip_looks_for_partial_files_once_for_each_package(
    pyload_core, add_package, monkeypatch
):
    first_package = add_package()
    second_package = add_package()
    links = [
        add_link(pyload_core, first_package, "s01e01.mkv"),
        add_link(pyload_core, first_package, "s01e02.mkv"),
        add_link(pyload_core, second_package, "s01e03.mkv"),
    ]
    remove_chunks = pyload_core.files._remove_chunks
    looked_for = []

    def record(folder, names):
        looked_for.append(sorted(names))
        remove_chunks(folder, names)

    monkeypatch.setattr(pyload_core.files, "_remove_chunks", record)

    pyload_core.api.skip_files(links)

    assert sorted(looked_for) == [["s01e01.mkv", "s01e02.mkv"], ["s01e03.mkv"]]
