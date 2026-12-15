import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from pyload.plugins.addons import ActivityLog as activity_log
from pyload.plugins.addons.ActivityLog import ActivityLog

STATION = SimpleNamespace(id=1, name="Zorblax Station S01")
REPORT = SimpleNamespace(id=2, name="Quux Report")


@pytest.fixture
def addon():
    stored = {}
    addon = ActivityLog.__new__(ActivityLog)
    addon.lock = threading.Lock()
    addon.config = {"entries": 20}
    addon.db = SimpleNamespace(store=stored.__setitem__, retrieve=stored.get)
    return addon


def link(pypack, name, error="", status="failed"):
    return SimpleNamespace(
        name=name, error=error, package=lambda: pypack, get_status_name=lambda: status
    )


def recent(addon):
    return [
        (entry["kind"], entry["name"], entry["detail"], entry["count"])
        for entry in json.loads(addon.recent())
    ]


def test_every_event_is_listed_with_the_latest_first(addon):
    addon.package_finished(STATION)
    addon.package_extracted(STATION)
    addon.package_extract_failed(REPORT)
    addon.media_library_not_moved(REPORT, "Folder not found: /library")
    addon.download_failed(link(REPORT, "quux.part1.rar", error="File too small"))
    addon.download_failed(link(STATION, "zorblax.e01.mkv", status="offline"))

    assert recent(addon) == [
        ("failed", "Zorblax Station S01", "zorblax.e01.mkv: offline", 1),
        ("failed", "Quux Report", "quux.part1.rar: File too small", 1),
        ("not_moved", "Quux Report", "Folder not found: /library", 1),
        ("extract_failed", "Quux Report", "", 1),
        ("extracted", "Zorblax Station S01", "", 1),
        ("finished", "Zorblax Station S01", "", 1),
    ]


def test_moved_files_are_listed_with_the_folder_they_share(addon):
    series = Path("/library/Zorblax Station")

    addon.media_library_moved(
        STATION, [series / "Season 01" / "e01.mkv", series / "Season 02" / "e01.mkv"]
    )

    assert recent(addon) == [("moved", "Zorblax Station S01", str(series), 2)]


def test_entries_in_a_row_about_one_package_are_counted_as_one(addon, monkeypatch):
    clock = iter([100, 200, 300, 400])
    monkeypatch.setattr(
        activity_log, "time", SimpleNamespace(time=lambda: next(clock))
    )

    addon.download_failed(link(STATION, "zorblax.e01.mkv", status="offline"))
    addon.download_failed(link(STATION, "zorblax.e02.mkv", status="offline"))
    addon.download_failed(link(REPORT, "quux.pdf", status="offline"))
    addon.download_failed(link(STATION, "zorblax.e03.mkv", status="offline"))

    assert recent(addon) == [
        ("failed", "Zorblax Station S01", "zorblax.e03.mkv: offline", 1),
        ("failed", "Quux Report", "quux.pdf: offline", 1),
        ("failed", "Zorblax Station S01", "zorblax.e02.mkv: offline", 2),
    ]
    assert [entry["time"] for entry in json.loads(addon.recent())] == [400, 300, 200]


def test_only_the_configured_number_of_entries_is_kept(addon):
    addon.config["entries"] = 2

    addon.package_finished(STATION)
    addon.package_finished(REPORT)
    addon.package_extracted(REPORT)

    assert [kind for kind, *_ in recent(addon)] == ["extracted", "finished"]
    assert [name for _, name, *_ in recent(addon)] == ["Quux Report", "Quux Report"]
