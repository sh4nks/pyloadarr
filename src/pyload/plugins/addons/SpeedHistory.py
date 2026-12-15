import json
from collections import deque

from ..base.addon import BaseAddon, expose


class SpeedHistory(BaseAddon):
    __name__ = "SpeedHistory"
    __type__ = "addon"
    __version__ = "0.01"
    __status__ = "testing"

    __config__ = [("enabled", "bool", "Activated", True)]

    __description__ = """Keep the download speed of the last half hour"""
    __license__ = "GPLv3"
    __authors__ = [("Peter Justin", "")]

    SAMPLE_SECONDS = 10
    KEPT_SAMPLES = 180

    def init(self):
        #: Nothing was loaded before the start, the time shown is the same from then on
        self.speeds = deque([0] * self.KEPT_SAMPLES, maxlen=self.KEPT_SAMPLES)

    def activate(self):
        self.periodical.start(self.SAMPLE_SECONDS)

    def deactivate(self):
        self.periodical.stop()

    def periodical_task(self):
        self.speeds.append(
            sum(
                pyfile.get_speed()
                for pyfile in self.pyload.thread_manager.get_active_files()
            )
        )

    @expose
    def recent(self):
        """
        Returns as JSON the seconds between two speeds and the speeds in bytes per
        second, the latest last.
        """
        return json.dumps(
            {"interval": self.SAMPLE_SECONDS, "speeds": list(self.speeds)}
        )
