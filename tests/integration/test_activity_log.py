import json

import pytest

from pyload.core.datatypes.enums import Destination


@pytest.fixture
def pypack(pyload_core):
    package_id = pyload_core.api.add_package(
        "Quux Report", ["http://localhost/Quux.Report.2031.pdf"], Destination.COLLECTOR
    )
    pyload_core.db.del_storage("ActivityLog", "entries")
    yield pyload_core.files.get_package(package_id)
    pyload_core.api.delete_packages([package_id])
    pyload_core.db.del_storage("ActivityLog", "entries")


def listed(pyload_core):
    entries = json.loads(pyload_core.api.service_call("ActivityLog.recent", []))
    return [(entry["kind"], entry["name"]) for entry in entries]


def test_events_of_the_core_and_of_other_addons_are_listed(pyload_core, pypack):
    addons = pyload_core.addon_manager

    addons.package_finished(pypack)
    addons.dispatch_event("package_extracted", pypack)
    addons.dispatch_event(
        "media_library_not_moved", pypack, "Folder not found: /library"
    )

    assert listed(pyload_core) == [
        ("not_moved", "Quux Report"),
        ("extracted", "Quux Report"),
        ("finished", "Quux Report"),
    ]


def test_nothing_is_listed_while_the_addon_is_off(pyload_core, pypack):
    addons = pyload_core.addon_manager

    addons.deactivate_addon("ActivityLog")
    addons.package_finished(pypack)
    addons.dispatch_event("package_extracted", pypack)
    addons.activate_addon("ActivityLog")

    assert listed(pyload_core) == []
