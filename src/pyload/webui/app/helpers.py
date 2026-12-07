import json
from functools import wraps

import flask
import flask_themes2

from pyload.core.utils.web.check import is_loopback_address

from .extensions import api


class JSONProvider(flask.json.provider.JSONProvider):
    """
    Plain `json` output, which API clients rely on byte for byte.
    """

    def dumps(self, obj, **kwargs):
        kwargs.setdefault("default", dict)
        return json.dumps(obj, **kwargs)

    def loads(self, s, **kwargs):
        return json.loads(s, **kwargs)


def render_base(messages):
    return render_template("base.html", messages=messages)


THEME_ID = "nova"


def static_file_url(filename):
    return flask_themes2.static_file_url(THEME_ID, filename)


def render_template(template, **context):
    return flask_themes2.render_theme_template(THEME_ID, template, **context)


def has_service(service_name):
    try:
        plugin, func = service_name.split(".")
    except ValueError:
        return False

    return api.has_service(plugin, func)


def config_check(config_key: list[str], not_found_msg: str = "Not Found"):
    """
    Decorator factory: Checks [config_key] config value and aborts with 404 if False.

    :param config_key: The config key to check (e.g., ["ClickNLoad", "enabled", "plugin"]).
    :param not_found_msg: Custom message for the 404 response.
    :return: A decorator to wrap view functions.
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not api.get_config_value(*config_key):
                return not_found_msg, 404
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def is_loopback_request(request=flask.request, check_source=True):
    if check_source:
        if any(
            request.headers.get(header)
            for header in ("X-Forwarded-For", "X-Real-IP", "Forwarded")
        ):
            return False

    return is_loopback_address(get_client_ip(request, ignore_proxyfix=True))


def get_client_ip(request=flask.request, ignore_proxyfix=False):
    remote_addr = request.remote_addr or "unknown"

    if ignore_proxyfix:
        # Return the TCP peer address before any trusted-proxy middleware rewrites it.
        proxy_fix_original = request.environ.get("werkzeug.proxy_fix.orig", {})
        return proxy_fix_original.get("REMOTE_ADDR", remote_addr)

    # Return the peer address resolved by the configured trusted-proxy middleware.
    return remote_addr
