import json
from types import SimpleNamespace

from pyload.plugins.addons.SpeedHistory import SpeedHistory


def test_speeds_of_the_running_downloads_are_added_up_and_the_oldest_is_dropped():
    downloads = []
    addon = SpeedHistory.__new__(SpeedHistory)
    addon.pyload = SimpleNamespace(
        thread_manager=SimpleNamespace(get_active_files=lambda: downloads)
    )
    addon.init()

    for speeds in ([1024, 512], [], [2048]):
        downloads[:] = [
            SimpleNamespace(get_speed=lambda speed=speed: speed) for speed in speeds
        ]
        addon.periodical_task()

    history = json.loads(addon.recent())
    assert history["interval"] == 10
    assert history["speeds"] == [0] * 177 + [1536, 0, 2048]
