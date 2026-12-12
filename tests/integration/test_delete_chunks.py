import os

from pyload.core.datatypes.enums import Destination


def add_link(core, package_id, file_name, status="queued"):
    file_id = core.db.add_link(
        f"https://localhost/{file_name}", file_name, "DefaultPlugin", package_id
    )
    pyfile = core.files.get_file(file_id)
    pyfile.set_status(status)
    pyfile.release()
    return file_id


def add_package(core, folder, file_name, status="queued"):
    package_id = core.files.add_package(folder, folder, Destination.COLLECTOR)
    add_link(core, package_id, file_name, status)
    return package_id


def write_files(core, folder, names):
    dl_folder = os.path.join(core.config.get("general", "storage_folder"), folder)
    os.makedirs(dl_folder, exist_ok=True)
    paths = [os.path.join(dl_folder, name) for name in names]
    for path in paths:
        with open(path, mode="wb") as fp:
            fp.write(b"partial")
    return paths


def write_chunks(core, folder, file_name):
    return write_files(
        core,
        folder,
        [f"{file_name}.chunks", f"{file_name}.chunk0", f"{file_name}.chunk1"],
    )


def test_delete_package_removes_chunks_of_unfinished_file(pyload_core):
    package_id = add_package(pyload_core, "Zorblax Station", "zorblax.station.s01e01.mkv")
    chunks = write_chunks(pyload_core, "Zorblax Station", "zorblax.station.s01e01.mkv")
    kept = write_files(
        pyload_core,
        "Zorblax Station",
        [
            "zorblax.station.s01e02.mkv.chunk0",
            "zorblax.station.s01e01.mkv.chunked",
            "zorblax.station.s01e01.mkv",
        ],
    )

    pyload_core.files.delete_package(package_id)

    assert [path for path in chunks if os.path.exists(path)] == []
    assert [path for path in kept if not os.path.exists(path)] == []


def test_delete_package_keeps_chunks_next_to_finished_file(pyload_core):
    package_id = add_package(
        pyload_core, "Mirelda Quest", "mirelda.quest.2031.mkv", status="finished"
    )
    chunks = write_chunks(pyload_core, "Mirelda Quest", "mirelda.quest.2031.mkv")

    pyload_core.files.delete_package(package_id)

    assert [path for path in chunks if not os.path.exists(path)] == []


def test_delete_package_keeps_chunks_another_package_saves_to(pyload_core):
    first_id = add_package(pyload_core, "Tovik Returns", "tovik.returns.2029.mkv")
    second_id = add_package(pyload_core, "Tovik Returns", "tovik.returns.2029.mkv")
    chunks = write_chunks(pyload_core, "Tovik Returns", "tovik.returns.2029.mkv")

    pyload_core.files.delete_package(second_id)
    assert [path for path in chunks if not os.path.exists(path)] == []

    pyload_core.files.delete_package(first_id)
    assert [path for path in chunks if os.path.exists(path)] == []


def test_delete_package_removes_chunks_of_chunks(pyload_core):
    name = "brindle.moor.s01e01.mkv.crypted"
    package_id = add_package(pyload_core, "Brindle Moor", name, status="aborted")
    chunks = write_files(
        pyload_core,
        "Brindle Moor",
        [
            f"{name}.chunk0",
            f"{name}.chunk1.chunk0",
            f"{name}.chunk1.chunks",
            f"{name}.mega_chunks",
        ],
    )

    pyload_core.files.delete_package(package_id)

    assert [path for path in chunks if os.path.exists(path)] == []


def test_delete_link_removes_chunks_of_unfinished_file(pyload_core):
    package_id = add_package(pyload_core, "Quorra Depths", "quorra.depths.s01e01.mkv")
    file_id = add_link(pyload_core, package_id, "quorra.depths.s01e02.mkv", "aborted")
    chunks = write_chunks(pyload_core, "Quorra Depths", "quorra.depths.s01e02.mkv")
    kept = write_chunks(pyload_core, "Quorra Depths", "quorra.depths.s01e01.mkv")
    kept += write_files(pyload_core, "Quorra Depths", ["quorra.depths.s01e02.mkv"])

    pyload_core.files.delete_link(file_id)
    removed = [path for path in chunks if not os.path.exists(path)]
    left = [path for path in kept if os.path.exists(path)]
    pyload_core.files.delete_package(package_id)

    assert removed == chunks
    assert left == kept


def test_delete_link_keeps_chunks_next_to_finished_file(pyload_core):
    package_id = add_package(pyload_core, "Halvard Run", "halvard.run.s01e01.mkv")
    file_id = add_link(pyload_core, package_id, "halvard.run.s01e02.mkv", "finished")
    chunks = write_chunks(pyload_core, "Halvard Run", "halvard.run.s01e02.mkv")

    pyload_core.files.delete_link(file_id)
    left = [path for path in chunks if os.path.exists(path)]
    pyload_core.files.delete_package(package_id)

    assert left == chunks


def test_delete_link_keeps_chunks_another_link_saves_to(pyload_core):
    package_id = add_package(pyload_core, "Velmont Hollow", "velmont.hollow.2033.mkv")
    mirror_id = add_link(pyload_core, package_id, "velmont.hollow.2033.mkv")
    chunks = write_chunks(pyload_core, "Velmont Hollow", "velmont.hollow.2033.mkv")
    first_id = next(
        file_id
        for file_id in pyload_core.files.get_package(package_id).get_children()
        if file_id != mirror_id
    )

    pyload_core.files.delete_link(mirror_id)
    assert [path for path in chunks if not os.path.exists(path)] == []

    pyload_core.files.delete_link(first_id)
    assert [path for path in chunks if os.path.exists(path)] == []
    assert pyload_core.files.get_package(package_id) is None


def chunk_that_cannot_be_removed(core, folder, file_name):
    path = os.path.join(
        core.config.get("general", "storage_folder"), folder, f"{file_name}.chunks"
    )
    os.makedirs(path)
    return path


def test_delete_package_goes_through_when_a_chunk_cannot_be_removed(pyload_core):
    package_id = add_package(pyload_core, "Osric Vale", "osric.vale.s01e01.mkv")
    blocked = chunk_that_cannot_be_removed(pyload_core, "Osric Vale", "osric.vale.s01e01.mkv")

    pyload_core.files.delete_package(package_id)

    assert os.path.isdir(blocked)
    assert package_id not in pyload_core.files.package_cache
    assert pyload_core.files.get_package(package_id) is None


def test_delete_link_goes_through_when_a_chunk_cannot_be_removed(pyload_core):
    package_id = add_package(pyload_core, "Pell Harbor", "pell.harbor.s01e01.mkv")
    file_id = add_link(pyload_core, package_id, "pell.harbor.s01e02.mkv", "aborted")
    last = add_link(pyload_core, package_id, "pell.harbor.s01e03.mkv")
    chunk_that_cannot_be_removed(pyload_core, "Pell Harbor", "pell.harbor.s01e02.mkv")
    cached = pyload_core.files.get_file(last)

    pyload_core.files.delete_link(file_id)
    order_of_the_last = cached.order
    pyload_core.files.delete_package(package_id)

    assert order_of_the_last == 1


def test_delete_package_removes_the_chunks_listed_after_one_that_cannot_be_removed(
    pyload_core, monkeypatch
):
    package_id = add_package(pyload_core, "Ravel Sound", "ravel.sound.s01e01.mkv")
    add_link(pyload_core, package_id, "ravel.sound.s01e02.mkv")
    chunk_that_cannot_be_removed(pyload_core, "Ravel Sound", "ravel.sound.s01e01.mkv")
    chunks = write_chunks(pyload_core, "Ravel Sound", "ravel.sound.s01e02.mkv")
    listdir = os.listdir
    monkeypatch.setattr(os, "listdir", lambda folder: sorted(listdir(folder)))

    pyload_core.files.delete_package(package_id)

    assert [path for path in chunks if os.path.exists(path)] == []
