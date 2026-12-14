import pytest

from pyload.core.datatypes.enums import Destination

URL = "https://files.test/file/zorblax-quux"
NAME_FROM_URL = "httpsfiles.testfilezorblax-quux"


@pytest.fixture
def link(pyload_core):
    package_id = pyload_core.files.add_package(
        "Zorblax Station", "Zorblax Station", Destination.COLLECTOR
    )
    link_id = pyload_core.db.add_link(URL, NAME_FROM_URL, "DefaultPlugin", package_id)
    yield package_id, link_id
    pyload_core.files.delete_package(package_id)


@pytest.mark.parametrize(
    "state, answer, stored",
    [
        (
            "aborted",
            ("Zorblax.Station.S01E01.mkv", 1234, 2, URL),
            ("Zorblax.Station.S01E01.mkv", 1234, "aborted"),
        ),
        ("aborted", (URL, 0, 1, URL), (NAME_FROM_URL, 0, "aborted")),
        (
            "finished",
            ("Zorblax.Station.S01E01.mkv", 1234, 2, URL),
            (NAME_FROM_URL, 0, "finished"),
        ),
    ],
)
def test_online_answer_names_a_link_that_is_not_waiting_for_its_download(
    pyload_core, link, state, answer, stored
):
    package_id, link_id = link
    pyfile = pyload_core.files.get_file(link_id)
    pyfile.set_status(state)
    pyfile.release()

    pyload_core.files.update_file_info([answer], package_id)

    data = pyload_core.api.get_file_data(link_id)
    assert (data.name, data.size, data.statusmsg) == stored
