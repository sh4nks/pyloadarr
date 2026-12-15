import json
import os
import time

from ..base.addon import BaseAddon, expose


class ActivityLog(BaseAddon):
    __name__ = "ActivityLog"
    __type__ = "addon"
    __version__ = "0.02"
    __status__ = "testing"

    __config__ = [
        ("enabled", "bool", "Activated", True),
        ("entries", "int", "Number of entries to keep", 20),
    ]

    __description__ = """Keep a list of the packages that were finished, extracted or moved, and of what failed"""
    __license__ = "GPLv3"
    __authors__ = [("Peter Justin", "")]

    EVENTS = (
        "package_extracted",
        "package_extract_failed",
        "media_library_moved",
        "media_library_not_moved",
    )

    def init(self):
        self.event_map = {event: event for event in self.EVENTS}

    def deactivate(self):
        #: The manager goes on calling the listeners of an addon that was switched off
        for event in self.EVENTS:
            self.m.remove_event(event, getattr(self, event))

    def record(self, kind, pypack, detail="", count=1, repeats=False):
        """
        :param repeats: the same thing is reported again when it is tried again, a
            detail that the entry has counted already is not counted once more
        """
        with self.lock:
            entries = self.db.retrieve("entries", [])
            entry = {"kind": kind, "name": pypack.name, "count": 0, "details": []}
            #: The failed links of one package are one entry, as are its moved files
            latest = [(old["kind"], old["name"]) for old in entries[:1]]
            if latest == [(kind, pypack.name)]:
                entry |= entries.pop(0)
            if repeats and detail in entry["details"]:
                count = 0
            elif repeats:
                entry["details"] = [*entry["details"], detail]
            entry |= {
                "time": int(time.time()),
                "package": pypack.id,
                "detail": detail,
                "count": entry["count"] + count,
            }
            self.db.store("entries", [entry, *entries][: self.config.get("entries")])

    def package_finished(self, pypack):
        self.record("finished", pypack)

    def download_failed(self, pyfile):
        reason = pyfile.error or pyfile.get_status_name()
        self.record(
            "failed", pyfile.package(), f"{pyfile.name}: {reason}", repeats=True
        )

    def package_extracted(self, pypack):
        self.record("extracted", pypack)

    def package_extract_failed(self, pypack):
        self.record("extract_failed", pypack)

    def media_library_moved(self, pypack, paths):
        folder = os.path.commonpath([path.parent for path in paths])
        self.record("moved", pypack, folder, len(paths))

    def media_library_not_moved(self, pypack, reason):
        self.record("not_moved", pypack, reason, repeats=True)

    @expose
    def recent(self):
        """
        Returns the kept entries as JSON, the latest first.
        """
        return json.dumps(self.db.retrieve("entries", []))
