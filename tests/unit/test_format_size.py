import pytest

from pyload.core.utils import format


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, "0.00 B"),
        (1, "1.00 B"),
        (1023, "1023.00 B"),
        (1024, "1.00 KiB"),
        (1536, "1.50 KiB"),
        (5 * 1024**3, "5.00 GiB"),
    ],
)
def test_size(value, expected):
    assert format.size(value) == expected


def test_speed_of_idle_server():
    assert format.speed(0) == "0.00 B/s"
