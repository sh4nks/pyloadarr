import pytest

from pyload.webui.app.package_names import name_for


@pytest.mark.parametrize(
    "file, name",
    [
        ("Zorblax.Station.S01E01.mkv", "Zorblax.Station.S01E01"),
        ("https://host.example/files/Zorblax.Station.S01E01.mkv", "Zorblax.Station.S01E01"),
        ("https://host.example/dl/Quux%20Report.pdf?token=1#top", "Quux Report"),
        ("Zorblax.Station.part1.rar", "Zorblax Station"),
        ("https://host.example/files/Zorblax.Station.part2.rar", "Zorblax Station"),
        ("Some_Archive.zip", "Some Archive"),
        ("Quux Report", "Quux Report"),
        ("https://www.host.example/file/AbCd123#key", "host.example"),
        ("https://host.example/folder/", "host.example"),
        ("https://host.example", "host.example"),
        ("https://host.example/.hidden", "host.example"),
        ("unknown.bin", "unknown"),
    ],
)
def test_package_is_named_after_its_file(file, name):
    assert name_for(file) == name
