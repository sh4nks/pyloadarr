import os
import secrets
from typing import Any

from cachelib.file import FileSystemCache

from pyload.core import Core

MEBIBYTE = 1024 * 1024

#: pyLoad options of the "webui" section that are only read when the web
#: interface starts; every other option is read from the core on each request.
RESTART_ONLY_WEBUI_OPTIONS = frozenset(
    {
        "enabled",
        "use_ssl",
        "develop",
        "ssl_certfile",
        "ssl_keyfile",
        "ssl_certchain",
        "host",
        "port",
        "prefix",
        "session_lifetime",
        "trusted_proxies",
    }
)


def stored_secret_key(userdir: str) -> str:
    """
    The key survives restarts so that sessions and CSRF tokens do too.
    """
    path = os.path.join(userdir, "data", "webui_secret_key")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        descriptor = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
    except FileExistsError:
        with open(path) as file:
            key = file.read().strip()
        if key:
            return key
        descriptor = os.open(path, os.O_WRONLY | os.O_TRUNC)

    key = secrets.token_hex(32)
    with os.fdopen(descriptor, "w") as file:
        file.write(key)
    return key


def session_cookie_name(use_ssl: bool, path_prefix: str, port: int) -> str:
    if not use_ssl:
        security_prefix = ""
    elif path_prefix:
        security_prefix = "__Secure-"
    else:
        security_prefix = "__Host-"
    return f"{security_prefix}pyload_session_{port}"


def session_store(userdir: str) -> FileSystemCache:
    directory = os.path.join(userdir, "data", "flask")
    os.makedirs(directory, exist_ok=True)
    return FileSystemCache(cache_dir=directory, mode=0o600)


def flask_config(core: Core) -> dict[str, Any]:
    """
    Everything the Flask app takes from pyLoad's own configuration.
    """
    webui = core.config["webui"]
    userdir = core.api.get_userdir()
    use_ssl = webui["use_ssl"]
    path_prefix = webui["prefix"].rstrip("/")
    develop = webui["develop"]

    return {
        "DEBUG": develop,
        "TEMPLATES_AUTO_RELOAD": develop,
        "EXPLAIN_TEMPLATE_LOADING": develop,
        "SECRET_KEY": stored_secret_key(userdir),
        "APPLICATION_ROOT": path_prefix or "/",
        "TRUSTED_PROXY_COUNT": webui["trusted_proxies"],
        "MAX_CONTENT_LENGTH": 16 * MEBIBYTE,
        "MAX_FORM_MEMORY_SIZE": 4 * MEBIBYTE,
        "WTF_CSRF_TIME_LIMIT": None,
        #: A compressed file gets another ETag, which is only compared with the one
        #: the browser sends for the endpoints named here
        "COMPRESS_STREAMING_ENDPOINT_CONDITIONAL": ["static", "_themes.static"],
        "SESSION_TYPE": "cachelib",
        "SESSION_CACHELIB": session_store(userdir),
        "SESSION_COOKIE_NAME": session_cookie_name(use_ssl, path_prefix, webui["port"]),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": use_ssl,
        "SESSION_PERMANENT": False,
        "SESSION_REFRESH_EACH_REQUEST": False,
        "PERMANENT_SESSION_LIFETIME": max(webui["session_lifetime"], 1) * 60,
    }
