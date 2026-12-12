import pytest

from pyload.webui.app.package_names import name_for


@pytest.mark.parametrize(
    "file, name",
    [
        ("Zorblax.Station.S01E01.mkv", "Zorblax.Station.S01E01"),
        ("https://host.example/files/Zorblax.Station.S01E01.mkv", "Zorblax.Station.S01E01"),
        ("https://host.example/dl/Quux%20Report.pdf?token=1#top", "Quux Report"),
        ("Zorblax.Station.part1.rar", "Zorblax Station"),
        ("Zorblax.Station.part1.RAR", "Zorblax Station"),
        ("https://host.example/files/Zorblax.Station.part2.rar", "Zorblax Station"),
        ("Some_Archive.zip", "Some Archive"),
        ("Some_Archive.7z.001", "Some Archive"),
        ("Some_Archive.r01", "Some Archive"),
        ("Quux Report", "Quux Report"),
        ("unknown.bin", "unknown"),
    ],
)
def test_package_is_named_after_its_file(file, name):
    assert name_for(file) == name


@pytest.mark.parametrize(
    "file, name",
    [
        ("Zorblax.Station.2031.mkv", "Zorblax.Station.2031"),
        ("episode-12.mp4", "episode-12"),
        ("Quux.Distro.24.04.iso", "Quux.Distro.24.04"),
        ("abcd1234.mkv", "abcd1234"),
    ],
)
def test_number_before_the_extension_stays_in_the_name(file, name):
    assert name_for(file) == name


@pytest.mark.parametrize(
    "url",
    [
        "https://www.host.example/file/AbCd123#key",
        "https://host.example/folder/",
        "https://host.example",
        "https://host.example/.hidden",
    ],
)
def test_url_without_a_file_name_gives_no_name(url):
    assert name_for(url) is None


@pytest.mark.parametrize(
    "url, name",
    [
        ("http://[bad/Quux.Report.pdf", "Quux.Report"),
        ("http://host]x/Quux.Report.pdf", "Quux.Report"),
        ("http://[bad/AbCd123", None),
    ],
)
def test_url_with_a_broken_host_is_read_as_text(url, name):
    assert name_for(url) == name
