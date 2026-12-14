from base64 import b64encode

import pytest

from pyload.core.datatypes.enums import Destination

LINKS = ["http://localhost/Quux.Report.2031.pdf", "http://localhost/Quux.Notes.pdf"]
ENCODED = b64encode("\n".join(LINKS).encode()).decode()


@pytest.fixture
def stored_links(pyload_core):
    package_ids = []

    def add(link):
        package_ids.append(
            pyload_core.api.add_package("Quux Report", [link], Destination.COLLECTOR)
        )
        stored = pyload_core.api.get_package_data(package_ids[-1]).links
        return [link.url for link in stored]

    yield add
    pyload_core.api.delete_packages(package_ids)


def test_package_and_the_addons_that_were_there_first_get_the_decoded_links(
    pyload_core, stored_links
):
    addons = pyload_core.addon_manager
    seen_by_addon = []

    def links_added(links, package_id):
        seen_by_addon.extend(links)

    addons.add_event("links_added", links_added)
    addons.deactivate_addon("Base64Links")
    addons.activate_addon("Base64Links")

    urls = stored_links(ENCODED)

    addons.remove_event("links_added", links_added)
    assert seen_by_addon == LINKS
    assert urls == LINKS


def test_encoded_links_are_left_alone_while_the_addon_is_off(pyload_core, stored_links):
    pyload_core.addon_manager.deactivate_addon("Base64Links")

    urls = stored_links(ENCODED)

    pyload_core.addon_manager.activate_addon("Base64Links")
    assert urls == [ENCODED]
