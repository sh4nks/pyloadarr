import sqlite3
import time
from operator import attrgetter

import pytest

from pyload.core.datatypes.enums import Destination

FOLDER = "http://localhost/duplicates/"


@pytest.fixture
def add_package(pyload_core):
    package_ids = []

    def add(name, files):
        package_ids.append(
            pyload_core.api.add_package(
                name, [FOLDER + file for file in files], Destination.COLLECTOR
            )
        )
        return package_ids[-1]

    yield add
    for package_id in package_ids:
        pyload_core.files.delete_package(package_id)


def links_of(core, package_id):
    return sorted(core.api.get_package_data(package_id).links, key=attrgetter("order"))


def skipped_of(core, package_id):
    return [
        (link.url.removeprefix(FOLDER), link.status == 4, link.error)
        for link in links_of(core, package_id)
    ]


def test_link_that_is_in_a_list_already_is_added_as_skipped(pyload_core, add_package):
    first = add_package("Zorblax Station", ["s01e01.mkv", "s01e02.mkv", "s01e03.mkv"])
    for link, status in zip(
        links_of(pyload_core, first), ["queued", "skipped", "decrypting"]
    ):
        pyfile = pyload_core.files.get_file(link.fid)
        pyfile.set_status(status)
        pyfile.release()

    second = add_package(
        "Paper Kites",
        ["s01e01.mkv/", "s01e02.mkv", "s01e03.mkv", "s01e04.mkv", "s01e04.mkv"],
    )

    assert skipped_of(pyload_core, second) == [
        ("s01e01.mkv/", True, "Already in package Zorblax Station"),
        ("s01e02.mkv", False, ""),
        ("s01e03.mkv", False, ""),
        ("s01e04.mkv", False, ""),
        ("s01e04.mkv", True, "Already in package Paper Kites"),
    ]


def test_link_that_was_loaded_before_is_added_as_skipped(pyload_core, add_package):
    first = add_package("Zorblax Station", ["s02e01.mkv"])
    pyfile = pyload_core.files.get_file(links_of(pyload_core, first)[0].fid)
    pyload_core.files.remember_finished(pyfile)
    pyfile.package().name = "Zorblax Station again"
    pyload_core.files.remember_finished(pyfile)
    pyfile.release()

    while_listed = skipped_of(
        pyload_core, add_package("Paper Kites", ["s02e01.mkv"])
    )
    pyload_core.files.delete_package(first)
    today = time.strftime("%Y-%m-%d")
    after_it_left = skipped_of(
        pyload_core, add_package("Quux Report", ["s02e01.mkv", "s02e02.mkv"])
    )

    assert while_listed == [("s02e01.mkv", True, "Already in package Zorblax Station")]
    assert after_it_left == [
        (
            "s02e01.mkv",
            True,
            f"Already loaded on {today} in package Zorblax Station again",
        ),
        ("s02e02.mkv", False, ""),
    ]


def test_container_that_is_added_again_is_not_skipped(pyload_core, add_package):
    add_package("Zorblax Station", ["zorblax.dlc"])

    again = add_package("Zorblax Station", ["zorblax.dlc", "zorblax.dlc"])

    assert skipped_of(pyload_core, again) == [("zorblax.dlc", False, "")] * 2


@pytest.mark.parametrize("whole_package", [True, False])
def test_duplicate_is_queued_when_the_link_it_stands_back_for_is_deleted(
    pyload_core, add_package, whole_package
):
    first = add_package("Zorblax Station", ["s03e01.mkv", "s03e02.mkv"])
    loaded = pyload_core.files.get_file(links_of(pyload_core, first)[1].fid)
    loaded.set_status("finished")
    loaded.release()
    second = add_package("Paper Kites", ["s03e01.mkv", "s03e02.mkv"])
    third = add_package("Quux Report", ["s03e01.mkv"])

    if whole_package:
        pyload_core.files.delete_package(first)
    else:
        for link in links_of(pyload_core, first):
            pyload_core.files.delete_link(link.fid)

    assert skipped_of(pyload_core, second) == [
        ("s03e01.mkv", False, ""),
        ("s03e02.mkv", True, "Already in package Zorblax Station"),
    ]
    assert skipped_of(pyload_core, third) == [
        ("s03e01.mkv", True, "Already in package Paper Kites")
    ]


def test_duplicate_is_added_as_it_is_when_the_setting_is_off(
    pyload_core, add_package, monkeypatch
):
    add_package("Zorblax Station", ["s04e01.mkv"])
    monkeypatch.setitem(
        pyload_core.config.config["download"]["skip_duplicates"], "value", False
    )

    second = add_package("Paper Kites", ["s04e01.mkv"])

    assert skipped_of(pyload_core, second) == [("s04e01.mkv", False, "")]


def test_remembered_link_cannot_be_read_from_the_database(pyload_core):
    db = pyload_core.db
    db.add_finished_link("MegaCoNz AbCd1234 Key_5678", "Zorblax Station", 0)

    stored = db.queue(
        lambda thread: thread.c.execute("SELECT key FROM finished_links").fetchall()
    )

    assert not [key for (key,) in stored if "Key_5678" in key]


def test_more_links_than_one_statement_takes_are_looked_up(pyload_core):
    db = pyload_core.db
    keys = [f"Zorblax {number}" for number in range(700)]
    db.add_finished_link(keys[650], "Zorblax Station", 0)
    limit = db.queue(
        lambda thread: thread.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 600)
    )

    try:
        found = db.get_finished_links(keys)
    finally:
        db.queue(
            lambda thread: thread.conn.setlimit(
                sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, limit
            )
        )

    assert found == [(keys[650], "Zorblax Station", 0)]


@pytest.mark.parametrize(
    "first, second, same",
    [
        (
            ("https://mega.nz/file/AbCd1234#Key_5678", "MegaCoNz"),
            ("http://mega.co.nz/#!AbCd1234!Key_5678", "MegaCoNz"),
            True,
        ),
        (
            ("https://mega.nz/folder/AbCd1234#Key_5678", "MegaCoNzFolder"),
            (
                "https://mega.nz/folder/AbCd1234#Key_5678/folder/EfGh5678",
                "MegaCoNzFolder",
            ),
            False,
        ),
        (
            ("https://multiup.io/download/abcd1234/zorblax", "MultiUpOrg"),
            ("https://multiup.io/download/efgh5678/quux", "MultiUpOrg"),
            False,
        ),
        (
            ("http://WWW.Files.example/zorblax/s01e01.mkv/", "DefaultPlugin"),
            ("https://files.example/zorblax/s01e01.mkv", "DefaultPlugin"),
            True,
        ),
        (
            ("https://files.example/zorblax/s01e01.mkv", "DefaultPlugin"),
            ("https://files.example/zorblax/s01e01.mkv", "NoSuchHoster"),
            False,
        ),
    ],
)
def test_two_spellings_of_a_link_have_one_key(pyload_core, first, second, same):
    key_of = pyload_core.plugin_manager.link_key

    assert (key_of(*first) == key_of(*second)) is same
