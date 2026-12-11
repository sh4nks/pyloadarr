import base64
import time
from types import SimpleNamespace

import pytest

from pyload.webui.app import auth

MAX_FAILURES = auth.MAX_FAILURES
WINDOW_SECONDS = auth.WINDOW_SECONDS


@pytest.fixture
def user(app, pyload_core):
    credentials = {"username": "nova_login", "password": "nova_login_password"}
    with app.app_context():
        pyload_core.api.add_user(credentials["username"], credentials["password"])
    yield credentials
    with app.app_context():
        pyload_core.api.remove_user(credentials["username"])


@pytest.fixture
def default_login(pyload_core, user, monkeypatch):
    """Makes the temporary user the default login, so the real one keeps its password."""
    monkeypatch.setattr(pyload_core, "DEFAULT_USERNAME", user["username"])
    monkeypatch.setattr(pyload_core, "DEFAULT_PASSWORD", user["password"])
    return user


@pytest.fixture
def clock(monkeypatch):
    fake = SimpleNamespace(now=1000.0, time=time.time)
    fake.monotonic = lambda: fake.now
    monkeypatch.setattr(auth, "time", fake)
    return fake


def wrong_password(user):
    return {"username": user["username"], "password": "wrong password"}


def fail_logins(client, user, count):
    for _ in range(count):
        response = client.post("/login", data=wrong_password(user))
        assert response.status_code == 200


def basic_auth(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_login_with_own_password_opens_the_dashboard(anonymous_client, user):
    response = anonymous_client.post("/login", data=user)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")
    assert anonymous_client.get("/dashboard").status_code == 200


def test_default_login_leads_to_the_set_password_page(anonymous_client, default_login):
    response = anonymous_client.post("/login", data=default_login)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/set-password")

    html = anonymous_client.get("/set-password").get_data(as_text=True)
    assert 'name="new_password"' in html
    assert 'name="new_password_repeat"' in html


def test_default_login_opens_no_session(anonymous_client, default_login):
    anonymous_client.post("/login", data=default_login)

    assert anonymous_client.get("/fragments/status").status_code == 401
    assert anonymous_client.get("/api/get_userdir").status_code == 401
    response = anonymous_client.get("/dashboard")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_set_password_page_needs_the_default_login_first(anonymous_client):
    for response in (
        anonymous_client.get("/set-password"),
        anonymous_client.post(
            "/set-password", data={"new_password": "new", "new_password_repeat": "new"}
        ),
    ):
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")


@pytest.mark.parametrize(
    "new_password, repeated",
    [("", ""), ("chosen password", "another password"), ("DEFAULT", "DEFAULT")],
)
def test_set_password_refuses_unusable_passwords(
    app, pyload_core, anonymous_client, default_login, new_password, repeated
):
    if new_password == "DEFAULT":
        new_password = repeated = default_login["password"]
    anonymous_client.post("/login", data=default_login)

    response = anonymous_client.post(
        "/set-password", data={"new_password": new_password, "new_password_repeat": repeated}
    )

    assert response.status_code == 200
    assert "notice-error" in response.get_data(as_text=True)
    assert anonymous_client.get("/fragments/status").status_code == 401
    with app.app_context():
        assert pyload_core.api.check_auth(**default_login)


def test_set_password_changes_the_password_and_signs_in(
    app, pyload_core, anonymous_client, default_login
):
    anonymous_client.post("/login", data=default_login)

    response = anonymous_client.post(
        "/set-password",
        data={"new_password": "chosen password", "new_password_repeat": "chosen password"},
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")
    assert anonymous_client.get("/dashboard").status_code == 200
    with app.app_context():
        assert pyload_core.api.check_auth(default_login["username"], "chosen password")
        assert not pyload_core.api.check_auth(**default_login)

    response = anonymous_client.get("/set-password")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_login_is_refused_after_too_many_failures(anonymous_client, user):
    fail_logins(anonymous_client, user, MAX_FAILURES)

    response = anonymous_client.post("/login", data=user)

    assert response.status_code == 429
    assert 0 < int(response.headers["Retry-After"]) <= WINDOW_SECONDS
    assert "Too many failed attempts" in response.get_data(as_text=True)
    assert anonymous_client.get("/fragments/status").status_code == 401


def test_login_works_again_when_the_failures_are_old_enough(anonymous_client, user, clock):
    fail_logins(anonymous_client, user, MAX_FAILURES)
    assert anonymous_client.post("/login", data=user).status_code == 429

    clock.now += WINDOW_SECONDS

    assert anonymous_client.post("/login", data=user).status_code == 302


def test_refused_attempts_do_not_extend_the_lockout(anonymous_client, user, clock):
    fail_logins(anonymous_client, user, MAX_FAILURES)
    clock.now += WINDOW_SECONDS - 1
    assert anonymous_client.post("/login", data=wrong_password(user)).status_code == 429

    clock.now += 1

    assert anonymous_client.post("/login", data=user).status_code == 302


def test_successful_login_forgets_earlier_failures(app, anonymous_client, user):
    fail_logins(anonymous_client, user, MAX_FAILURES - 1)
    assert app.test_client().post("/login", data=user).status_code == 302

    fail_logins(anonymous_client, user, MAX_FAILURES - 1)

    assert anonymous_client.post("/login", data=user).status_code == 302


def test_login_of_another_user_keeps_the_failures(app, pyload_core, anonymous_client, user):
    other_user = {
        "username": pyload_core.DEFAULT_USERNAME,
        "password": pyload_core.DEFAULT_PASSWORD,
    }
    fail_logins(anonymous_client, user, MAX_FAILURES - 1)
    assert app.test_client().post("/login", data=other_user).status_code == 302

    fail_logins(anonymous_client, user, 1)

    assert anonymous_client.post("/login", data=user).status_code == 429


def test_failed_logins_of_another_address_do_not_count(anonymous_client, user):
    for _ in range(MAX_FAILURES):
        anonymous_client.post(
            "/login", data=wrong_password(user), environ_base={"REMOTE_ADDR": "192.0.2.7"}
        )

    assert anonymous_client.post("/login", data=user).status_code == 302


@pytest.mark.parametrize("path", ["/api/openapi.json", "/api"])
def test_basic_auth_is_refused_after_too_many_failures(anonymous_client, user, path):
    wrong = basic_auth(user["username"], "wrong password")
    for _ in range(MAX_FAILURES):
        assert anonymous_client.get(path, headers=wrong).status_code == 403

    response = anonymous_client.get(path, headers=basic_auth(**user))

    assert response.status_code == 429
    assert 0 < int(response.headers["Retry-After"]) <= WINDOW_SECONDS


def test_api_documentation_asks_a_visitor_for_basic_auth(anonymous_client):
    response = anonymous_client.get("/api/openapi.json")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Basic")


def test_api_documentation_is_shown_to_a_signed_in_admin(user_client):
    assert user_client.get("/api/openapi.json").status_code == 200


def test_api_documentation_is_refused_to_a_signed_in_user(list_only_client):
    assert list_only_client.get("/api/openapi.json").status_code == 403


def test_api_documentation_is_refused_to_basic_auth_of_a_user(
    list_only_client, anonymous_client
):
    credentials = basic_auth("nova_list_only", "nova_list_only_password")

    assert anonymous_client.get("/api/openapi.json", headers=credentials).status_code == 403


def test_failed_basic_auth_counts_for_the_login_page(anonymous_client, user):
    wrong = basic_auth(user["username"], "wrong password")
    for _ in range(MAX_FAILURES):
        anonymous_client.get("/api/openapi.json", headers=wrong)

    assert anonymous_client.post("/login", data=user).status_code == 429
