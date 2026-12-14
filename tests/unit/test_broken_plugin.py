from types import SimpleNamespace

import pytest

from pyload.core.network.exceptions import Fail
from pyload.plugins.base.hoster import BaseHoster


class BrokenPlugin(BaseHoster):
    __status__ = "broken"


def test_link_of_a_broken_plugin_fails_with_the_reason():
    plugin = object.__new__(BrokenPlugin)
    plugin._ = lambda text: text
    plugin.log_debug = lambda *args: None
    plugin.pyfile = SimpleNamespace(error="")

    with pytest.raises(Fail):
        plugin._initialize()

    assert plugin.pyfile.error == "Plugin is temporarily unavailable"
