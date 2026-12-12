import pytest

from pyload.core.utils import format


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, "0.00 B"),
        (1, "1.00 B"),
        (1536, "1.50 KiB"),
    ],
)
def test_size(value, expected):
    assert format.size(value) == expected


def test_speed_of_idle_server():
    assert format.speed(0) == "0.00 B/s"
