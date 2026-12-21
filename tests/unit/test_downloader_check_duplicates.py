from types import SimpleNamespace

import pytest

from pyload.core.network.exceptions import Skip
from pyload.plugins.base.downloader import BaseDownloader


def test_second_link_to_a_file_says_which_package_has_the_first():
    def link(package_name, status):
        package = SimpleNamespace(folder="Zorblax Station", name=package_name)
        return SimpleNamespace(
            name="s01e01.mkv", status=status, package=lambda: package
        )

    plugin = object.__new__(BaseDownloader)
    plugin._ = str
    plugin.pyfile = link("Paper Kites", 7)
    plugin.pyload = SimpleNamespace(
        files=SimpleNamespace(cache={1: plugin.pyfile, 2: link("Zorblax Station", 12)})
    )

    with pytest.raises(Skip, match="in package Zorblax Station$"):
        plugin.check_duplicates()
