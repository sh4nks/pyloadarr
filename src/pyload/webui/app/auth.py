"""
Who is making the request.

A login session stores only the user's id and an auth token. The user is read
from the database once per request, so a role or permission change applies to
the next request and a password change or removal ends the session.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import wraps
from typing import Any, Self, cast

import flask
import werkzeug.routing
from flask.typing import ResponseReturnValue
from werkzeug.local import LocalProxy

from pyload.core.api import Perms, Role, has_permission

from .extensions import api, csrf
from .helpers import get_client_ip

USER_ID = "user_id"
AUTH_TOKEN = "auth_token"
MAX_FAILURES = 5
WINDOW_SECONDS = 300


@dataclass(frozen=True)
class User:
    id: int
    name: str
    role: int
    permission: int

    is_authenticated = True

    @classmethod
    def from_login(cls, login: Mapping[str, Any]) -> Self:
        return cls(login["id"], login["name"], login["role"], login["permission"])

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    def can(self, perm: str) -> bool:
        if self.is_admin:
            return True
        return perm != "ADMIN" and has_permission(self.permission, Perms[perm])


class AnonymousUser:
    id = None
    name = "Anonymous"
    is_authenticated = False
    is_admin = False

    def can(self, perm: str) -> bool:
        return False


def permlist() -> list[str]:
    return [name for name in Perms.__members__ if name != "ANY"]


def get_permission(userperms: int) -> dict[str, bool]:
    """
    Returns a dict with permission key.

    :param userperms: permission bits
    """
    return {
        name: has_permission(userperms, getattr(Perms, name).value)
        for name in permlist()
    }


def set_permission(perms: Mapping[str, bool]) -> int:
    """
    generates permission bits from dictionary.

    :param perms: dict
    """
    permission = 0
    for name in permlist():
        if name.startswith("_"):
            continue

        if name in perms and perms[name]:
            permission |= getattr(Perms, name)

    return permission


def load_user_from_session() -> User | AnonymousUser:
    session = flask.session
    if USER_ID not in session:
        return AnonymousUser()

    login = api.pyload.db.get_user_login(session[USER_ID])
    if not login or login["auth_token"] != session.get(AUTH_TOKEN):
        session.clear()
        return AnonymousUser()

    return User.from_login(login)


def get_current_user() -> User | AnonymousUser:
    if "current_user" not in flask.g:
        flask.g.current_user = load_user_from_session()
    return flask.g.current_user


# ``AnonymousUser`` stands in for signed-out visitors and only has the part of
# ``User`` that is reachable without an ``is_authenticated`` check
current_user: User = cast(Any, LocalProxy(get_current_user))


def login_user(user_id: int) -> None:
    """
    Start a session for the user under a new session id, dropping whatever
    the visitor's session held before.
    """
    login = api.pyload.db.get_user_login(user_id)
    session = flask.session
    session.clear()
    session.permanent = True
    session[USER_ID] = login["id"]
    session[AUTH_TOKEN] = login["auth_token"]
    flask.current_app.session_interface.regenerate(session)  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    flask.g.current_user = User.from_login(login)


def logout_user() -> None:
    flask.session.clear()
    flask.g.current_user = AnonymousUser()


class TooManyFailedLogins(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"Too many failed logins, retry in {retry_after} seconds")
        self.retry_after = retry_after


class FailedLoginThrottle:
    def __init__(
        self, max_failures: int = MAX_FAILURES, window_seconds: int = WINDOW_SECONDS
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def seconds_until_allowed(self, client: str) -> int:
        with self._lock:
            now = time.monotonic()
            failures = self._recent_failures(client, now)
            if len(failures) < self.max_failures:
                return 0
            return math.ceil(failures[0] + self.window_seconds - now)

    def record_failure(self, client: str) -> None:
        with self._lock:
            now = time.monotonic()
            for known_client in list(self._failures):
                self._recent_failures(known_client, now)
            self._failures.setdefault(client, deque()).append(now)

    def forget(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)

    def _recent_failures(self, client: str, now: float) -> Sequence[float]:
        failures = self._failures.get(client)
        if failures is None:
            return ()
        while failures and failures[0] <= now - self.window_seconds:
            failures.popleft()
        if not failures:
            del self._failures[client]
        return failures


def throttled_check_auth(username: str, password: str) -> dict[str, Any]:
    """
    Check a login like `api.check_auth`, counting failures per client address
    and user name, so that logging in as one user leaves the failures for
    another user in place.

    Raises TooManyFailedLogins instead of checking the password while the
    client is locked out.
    """
    throttle: FailedLoginThrottle = flask.current_app.extensions["login_throttle"]
    client_ip = get_client_ip()
    client = f"{client_ip} {username}"

    retry_after = throttle.seconds_until_allowed(client)
    if retry_after:
        flask.current_app.logger.warning(
            f"Too many failed logins, refusing further attempts for {retry_after} seconds [CLIENT: {client_ip}]"
        )
        raise TooManyFailedLogins(retry_after)

    user_info = api.check_auth(username, password)
    if user_info:
        throttle.forget(client)
    else:
        throttle.record_failure(client)
    return user_info


def redirect_to_login() -> ResponseReturnValue:
    page = flask.request.endpoint.split(".")[-1]  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
    return flask.redirect(flask.url_for("app.login", next=page))


def get_redirect_url(fallback: str) -> str:
    next_arg = flask.request.values.get("next")
    redirect_url = flask.url_for(fallback)
    if next_arg and next_arg != "login":  # don't redirect to same location
        try:
            redirect_url = flask.url_for(f"app.{next_arg}")
        except werkzeug.routing.BuildError:
            pass

    return redirect_url


def login_required[**P](
    perm: str, unauthorized: Callable[[], ResponseReturnValue] = redirect_to_login
) -> Callable[[Callable[P, ResponseReturnValue]], Callable[P, ResponseReturnValue]]:
    def decorator(func: Callable[P, ResponseReturnValue]) -> Callable[P, ResponseReturnValue]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> ResponseReturnValue:
            if not current_user.is_authenticated:
                return unauthorized()

            if not current_user.can(perm):
                return "Forbidden", 403

            return func(*args, **kwargs)

        return wrapper

    return decorator


class InvalidApiKey(Exception):
    pass


def mask_api_key(api_key: str) -> str:
    return f"{api_key[:4]}********{api_key[-4:]}" if len(api_key) > 8 else "*" * 8


def load_user_from_api_key(api_key: str) -> User:
    log = flask.current_app.logger
    client = get_client_ip()

    checked = api.check_apikey(api_key)
    key: Any = checked.get("data")
    login = api.pyload.db.get_user_login(key["user_id"]) if checked["success"] else None
    if not login:
        log.error(
            f"API authentication failed using API key {mask_api_key(api_key)} [CLIENT: {client}]"
        )
        raise InvalidApiKey(checked.get("error", "Invalid API key"))

    unused_for_an_hour = time.time() * 1000 >= key["last_used"] + 3_600_000
    if unused_for_an_hour:
        log.info(
            f"API authentication successful for user '{login['name']}' "
            f"using the '{key['name']}' API key [CLIENT: {client}]"
        )
    return User.from_login(login)


def api_login_required[**P](
    func: Callable[P, ResponseReturnValue],
) -> Callable[P, ResponseReturnValue]:
    """
    Let a request in by its API key or, without one, by its login session.

    The view is CSRF exempt for the sake of API keys; a request relying on the
    session has its CSRF token checked here.
    """
    view: Callable[P, ResponseReturnValue] = csrf.exempt(func)  # pyright: ignore[reportAssignmentType]

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> ResponseReturnValue:
        api_key = flask.request.headers.get("X-API-Key")

        if api_key is not None:
            try:
                flask.g.current_user = load_user_from_api_key(api_key)
            except InvalidApiKey as exc:
                return flask.jsonify({"error": str(exc)}), 401

        elif current_user.is_authenticated:
            csrf.protect()

        else:
            flask.current_app.logger.error(
                f"API authentication failed using session [CLIENT: {get_client_ip()}]"
            )
            return flask.jsonify({"error": "Invalid API credentials"}), 401

        return view(*args, **kwargs)

    return wrapper


def rate_limit[**P](
    count: int = 100, period: int = 60
) -> Callable[[Callable[P, ResponseReturnValue]], Callable[P, ResponseReturnValue]]:
    """
    Rate limiting decorator for endpoints.

    :param count: Maximum number of requests allowed
    :param period: Time period in seconds

    Usage:
        @rate_limit(count=100, period=60)
        def my_endpoint():
            ...

    Returns 429 (Too Many Requests) when limit is exceeded.
    """

    def decorator(func: Callable[P, ResponseReturnValue]) -> Callable[P, ResponseReturnValue]:
        if type(count) != int or type(period) != int:
            raise TypeError("Count and period must be integer")
        if count < 1:
            raise ValueError(f"Invalid count: {count}. Must be larger than 0.")
        if period not in (1, 60, 3600, 86400):
            raise ValueError(f"Invalid period: {period}. Use 1, 60, 3600 or 86400.")

        requests_by_client: dict[str, list[float]] = {}
        lock = threading.Lock()

        def forget_requests_before(cutoff_time: float) -> None:
            for client, timestamps in list(requests_by_client.items()):
                recent = [
                    timestamp for timestamp in timestamps if timestamp > cutoff_time
                ]
                if recent:
                    requests_by_client[client] = recent
                else:
                    del requests_by_client[client]

        def count_request(client_ip: str, current_time: float) -> tuple[bool, int, float]:
            with lock:
                forget_requests_before(current_time - period)
                timestamps = requests_by_client.get(client_ip, [])
                allowed = len(timestamps) < count
                if allowed:
                    timestamps = requests_by_client.setdefault(client_ip, timestamps)
                    timestamps.append(current_time)
                return allowed, len(timestamps), min(timestamps)

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> ResponseReturnValue:
            client_ip = get_client_ip()
            current_time = time.time()
            allowed, request_count, oldest_request = count_request(
                client_ip, current_time
            )

            if not allowed:
                retry_after = max(0, math.ceil(oldest_request + period - current_time))
                flask.current_app.logger.warning(
                    f"Rate limit exceeded for IP {client_ip}: "
                    f"{request_count} requests in {period} "
                    f"(limit: {count}/{period})"
                )

                response = flask.json.jsonify(
                    {
                        "error": "Rate limit exceeded",
                        "message": f"Too many requests. Limit: {count} per {period}",
                        "retry_after": retry_after,
                    }
                )
                response.status_code = 429
                response.headers["Retry-After"] = str(retry_after)
                response.headers["X-RateLimit-Limit"] = str(count)
                response.headers["X-RateLimit-Remaining"] = "0"
                response.headers["X-RateLimit-Reset"] = str(
                    int(oldest_request + period)
                )
                return response

            response = flask.make_response(func(*args, **kwargs))
            response.headers["X-RateLimit-Limit"] = str(count)
            response.headers["X-RateLimit-Remaining"] = str(count - request_count)
            response.headers["X-RateLimit-Reset"] = str(int(oldest_request + period))
            return response

        return wrapper

    return decorator
