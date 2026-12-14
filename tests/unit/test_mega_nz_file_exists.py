from types import SimpleNamespace

import pytest

from pyload.core.network.exceptions import Skip
from pyload.plugins.downloaders.MegaCoNz import MegaCoNz

FILE = "Zorblax.Station.mkv"


def plugin_for(storage_folder, link_name):
    settings = {
        "skip_existing": True,
        "storage_folder": str(storage_folder),
        "folder_per_package": True,
    }
    plugin = object.__new__(MegaCoNz)
    plugin._ = lambda text: text
    plugin.pyfile = SimpleNamespace(
        id=1, name=link_name, package=lambda: SimpleNamespace(folder="Zorblax Station")
    )
    plugin.pyload = SimpleNamespace(
        config=SimpleNamespace(get=lambda section, option: settings[option]),
        files=SimpleNamespace(cache={}),
        db=SimpleNamespace(find_duplicates=lambda *args: None),
    )
    return plugin


def check_that_skips(plugin):
    try:
        plugin.check_duplicates()
    except Skip:
        return "check_duplicates"
    try:
        plugin.check_exists(FILE)
    except Skip:
        return "check_exists"


@pytest.mark.parametrize(
    "link_name, files, skipped_by",
    [
        (f"{FILE}.crypted", [f"{FILE}.crypted"], None),
        (f"{FILE}.crypted", [f"{FILE}.crypted", FILE], None),
        (f"{FILE}.crypted", [FILE], "check_exists"),
        (FILE, [FILE], "check_duplicates"),
    ],
)
def test_what_an_interrupted_download_left_is_not_taken_for_the_finished_file(
    tmp_path, link_name, files, skipped_by
):
    (tmp_path / "Zorblax Station").mkdir()
    for name in files:
        (tmp_path / "Zorblax Station" / name).write_bytes(b"content")

    assert check_that_skips(plugin_for(tmp_path, link_name)) == skipped_by


@pytest.mark.parametrize(
    "name, folder, status, skipped_by",
    [
        (FILE, "Zorblax Station", 12, "check_duplicates"),
        (FILE, "Zorblax Station", 9, None),
        (FILE, "Paper Kites", 12, None),
        ("Quux.mkv", "Zorblax Station", 12, None),
    ],
)
def test_second_link_to_a_file_that_is_in_work_in_its_package_is_skipped(
    tmp_path, name, folder, status, skipped_by
):
    plugin = plugin_for(tmp_path, f"{FILE}.crypted")
    plugin.pyload.files.cache[2] = SimpleNamespace(
        name=f"{name}.crypted",
        status=status,
        pluginname="MegaCoNz",
        package=lambda: SimpleNamespace(folder=folder),
    )

    assert check_that_skips(plugin) == skipped_by
