import math
import threading
import time
from collections import deque

import flask

from .helpers import get_client_ip

EXTENSION_KEY = "login_throttle"
MAX_FAILURES = 5
WINDOW_SECONDS = 300


class TooManyFailedLogins(Exception):
    def __init__(self, retry_after):
        super().__init__(f"Too many failed logins, retry in {retry_after} seconds")
        self.retry_after = retry_after


class FailedLoginThrottle:
    def __init__(self, max_failures=MAX_FAILURES, window_seconds=WINDOW_SECONDS):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures = {}
        self._lock = threading.Lock()

    def seconds_until_allowed(self, client):
        with self._lock:
            now = time.monotonic()
            failures = self._recent_failures(client, now)
            if len(failures) < self.max_failures:
                return 0
            return math.ceil(failures[0] + self.window_seconds - now)

    def record_failure(self, client):
        with self._lock:
            now = time.monotonic()
            for known_client in list(self._failures):
                self._recent_failures(known_client, now)
            self._failures.setdefault(client, deque()).append(now)

    def forget(self, client):
        with self._lock:
            self._failures.pop(client, None)

    def _recent_failures(self, client, now):
        failures = self._failures.get(client)
        if failures is None:
            return ()
        while failures and failures[0] <= now - self.window_seconds:
            failures.popleft()
        if not failures:
            del self._failures[client]
        return failures


def throttled_check_auth(username, password):
    """
    Check a login like `api.check_auth`, counting failures per client address.

    Raises TooManyFailedLogins instead of checking the password while the
    client is locked out.
    """
    api = flask.current_app.config["PYLOAD_API"]
    throttle = flask.current_app.extensions[EXTENSION_KEY]
    client_ip = get_client_ip()

    retry_after = throttle.seconds_until_allowed(client_ip)
    if retry_after:
        flask.current_app.logger.warning(
            f"Too many failed logins, refusing further attempts for {retry_after} seconds [CLIENT: {client_ip}]"
        )
        raise TooManyFailedLogins(retry_after)

    user_info = api.check_auth(username, password)
    if user_info:
        throttle.forget(client_ip)
    else:
        throttle.record_failure(client_ip)
    return user_info
