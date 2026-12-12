import json
from collections.abc import Sequence
from typing import Any

import flask
import flask_themes2

from pyload.core.datatypes.data import ServerStatus
from pyload.core.datatypes.pyfile import PyFile
from pyload.core.utils.web.check import is_loopback_address

from .extensions import api


class JSONProvider(flask.json.provider.JSONProvider):
    """
    Plain `json` output, which API clients rely on byte for byte.
    """

    def dumps(self, obj: Any, **kwargs: Any) -> str:
        kwargs.setdefault("default", dict)
        return json.dumps(obj, **kwargs)

    def loads(self, s: str | bytes, **kwargs: Any) -> Any:
        return json.loads(s, **kwargs)


def render_base(messages: Sequence[str]) -> str:
    return render_template("base.html", messages=messages)


THEME_ID = "nova"


def static_file_url(filename: str) -> str:
    return flask_themes2.static_file_url(THEME_ID, filename)


def render_template(template: str, **context: Any) -> str:
    return flask_themes2.render_theme_template(THEME_ID, template, **context)


def has_service(service_name: str) -> bool:
    try:
        plugin, func = service_name.split(".")
    except ValueError:
        return False

    return api.has_service(plugin, func)


def pause_reason(status: ServerStatus) -> str | None:
    if not status.pause:
        return None if status.download else "time"
    try:
        space_left = api.free_space() >> 20
    except OSError:
        #: the download folder is missing
        return "user"
    if space_left < api.get_config_value("general", "min_free_space"):
        return "space"
    return "user"


def running_downloads() -> int:
    #: status.active also counts the links that decrypter and addon threads work on
    return sum(
        isinstance(thread.active, PyFile)
        for thread in api.pyload.thread_manager.threads
    )


def download_limits() -> dict[str, int]:
    return {
        option: api.get_config_value("download", option)
        for option in ("max_downloads", "chunks")
    }


def is_loopback_request(request: flask.Request = flask.request, check_source: bool = True) -> bool:
    if check_source:
        if any(
            request.headers.get(header)
            for header in ("X-Forwarded-For", "X-Real-IP", "Forwarded")
        ):
            return False

    return is_loopback_address(get_client_ip(request, ignore_proxyfix=True))


def get_client_ip(request: flask.Request = flask.request, ignore_proxyfix: bool = False) -> str:
    remote_addr = request.remote_addr or "unknown"

    if ignore_proxyfix:
        # Return the TCP peer address before any trusted-proxy middleware rewrites it.
        proxy_fix_original: dict[str, str] = request.environ.get("werkzeug.proxy_fix.orig", {})
        return proxy_fix_original.get("REMOTE_ADDR", remote_addr)

    # Return the peer address resolved by the configured trusted-proxy middleware.
    return remote_addr
