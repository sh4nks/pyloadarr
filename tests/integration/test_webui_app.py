"""How the Flask app is put together: configuration, mounting, sessions, errors."""

import logging
import os
import stat
from base64 import standard_b64encode

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from werkzeug.test import Client

from pyload.core.api import Perms, Role
from pyload.core.datatypes.enums import Destination
from pyload.webui.app.config import RESTART_ONLY_WEBUI_OPTIONS, stored_secret_key

CLICK_N_LOAD_URL = "http://localhost:9666"
RESTART_HINT = "Takes effect after a restart."


def encrypted_for_click_n_load(text):
    key = b"0123456789abcdef"
    plain = text.encode()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(key)).encryptor()
    crypted = encryptor.update(plain + b"\x00" * (16 - len(plain) % 16))
    return {
        "jk": f"function f() {{ return '{key.hex()}'; }}",
        "crypted": standard_b64encode(crypted).decode(),
    }


@pytest.fixture
def storage_folder(pyload_core, tmp_path):
    original = pyload_core.config.get("general", "storage_folder")
    pyload_core.config.set("general", "storage_folder", str(tmp_path))
    yield tmp_path
    pyload_core.config.set("general", "storage_folder", original)


@pytest.fixture
def click_n_load(pyload_core):
    original = pyload_core.config.get_plugin("ClickNLoad", "enabled")
    pyload_core.config.set_plugin("ClickNLoad", "enabled", True)
    yield
    pyload_core.config.set_plugin("ClickNLoad", "enabled", original)


@pytest.fixture
def temporary_user(pyload_core):
    username, password = "webui_app_user", "webui_app_password"
    pyload_core.api.add_user(username, password)
    yield username, password
    pyload_core.api.remove_user(username)


def test_secret_key_survives_a_restart(tmp_path):
    first = stored_secret_key(str(tmp_path))

    assert len(first) >= 32
    assert stored_secret_key(str(tmp_path)) == first


def test_secret_key_file_is_private(tmp_path):
    stored_secret_key(str(tmp_path))

    key_file = tmp_path / "data" / "webui_secret_key"
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600


def test_environment_overrides_the_flask_config(new_app, monkeypatch):
    assert new_app().config["SESSION_COOKIE_SECURE"] is False

    monkeypatch.setenv("PYLOADARR_SESSION_COOKIE_SECURE", "true")

    assert new_app().config["SESSION_COOKIE_SECURE"] is True


def test_login_redirects_to_a_path_on_the_same_site(signed_in_client):
    response = signed_in_client.get("/login?next=queue")

    assert response.status_code == 302
    assert response.headers["Location"] == "/queue"


def test_session_ends_when_the_password_changes_outside_a_request(
    app, pyload_core, temporary_user
):
    username, password = temporary_user
    client = app.test_client()
    client.post("/login", data={"username": username, "password": password})
    assert client.get("/fragments/status").status_code == 200

    assert pyload_core.api.change_password(username, password, "another password")

    assert client.get("/fragments/status").status_code == 401


def test_a_permission_change_reaches_the_running_session(
    app, pyload_core, temporary_user
):
    username, password = temporary_user
    client = app.test_client()
    client.post("/login", data={"username": username, "password": password})

    pyload_core.api.set_user_permission(username, 0, Role.USER)
    assert client.get("/fragments/status").status_code == 403

    pyload_core.api.set_user_permission(username, Perms.LIST, Role.USER)
    assert client.get("/fragments/status").status_code == 200


def test_a_request_asks_the_database_about_the_user_once(
    pyload_core, user_client, monkeypatch
):
    lookups = []
    login_of = pyload_core.db.get_user_login
    monkeypatch.setattr(
        pyload_core.db,
        "get_user_login",
        lambda user_id: lookups.append(user_id) or login_of(user_id),
    )

    assert user_client.get("/fragments/downloads").status_code == 200

    assert len(lookups) == 1


def test_server_status_is_only_read_where_it_is_shown(
    pyload_core, user_client, monkeypatch
):
    reads = []
    status_server = pyload_core.api.status_server
    monkeypatch.setattr(
        pyload_core.api, "status_server", lambda: reads.append(1) or status_server()
    )

    user_client.get("/fragments/downloads")
    assert reads == []

    user_client.get("/fragments/status")
    assert reads == [1]


def test_unexpected_error_is_logged_and_answered_with_the_error_page(
    app, pyload_core, user_client, monkeypatch, caplog
):
    def broken():
        raise RuntimeError("queue is broken")

    monkeypatch.setitem(app.config, "PROPAGATE_EXCEPTIONS", False)
    monkeypatch.setattr(pyload_core.api, "get_queue", broken)

    with caplog.at_level(logging.ERROR):
        response = user_client.get("/queue")

    assert response.status_code == 500
    assert "exception occurred" in response.get_data(as_text=True)
    assert any(
        record.levelno == logging.ERROR and record.exc_info for record in caplog.records
    )


def test_csrf_error_for_a_json_request_is_json(app, user_client, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)

    response = user_client.post(
        "/fragments/server/resume",
        data="{}",
        content_type="application/json; charset=utf-8",
    )

    assert response.status_code == 400
    assert response.get_json() == {"error": "CSRF token is invalid"}


def test_csrf_error_of_a_signed_in_user_is_a_bad_request(app, user_client, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)

    response = user_client.post("/fragments/server/resume", headers={"HX-Request": "true"})

    assert response.status_code == 400


def test_csrf_error_after_the_session_ended_sends_htmx_to_the_login(app, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)

    response = app.test_client().post(
        "/fragments/server/resume", headers={"HX-Request": "true"}
    )

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_csrf_error_after_the_session_ended_redirects_to_the_login(app, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)

    response = app.test_client().post("/logout")

    assert response.status_code == 302
    assert response.headers["Location"] == "/login"


def test_download_of_a_file_with_a_percent_sign_in_its_name(
    user_client, storage_folder
):
    (storage_folder / "50%25 off.txt").write_text("half price")

    response = user_client.get("/files/get/50%2525%20off.txt")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "half price"
    assert "attachment" in response.headers["Content-Disposition"]


def test_download_stays_inside_the_download_folder(user_client, storage_folder):
    (storage_folder.parent / "outside.txt").write_text("outside")

    assert user_client.get("/files/get/../outside.txt").status_code == 404
    assert user_client.get("/files/get/%2E%2E/outside.txt").status_code == 404


def test_download_does_not_follow_a_link_out_of_the_download_folder(
    user_client, storage_folder, tmp_path_factory
):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.txt").write_text("secret")
    (storage_folder / "link.txt").symlink_to(outside / "secret.txt")
    (storage_folder / "escape").symlink_to(outside, target_is_directory=True)

    assert user_client.get("/files/get/link.txt").status_code == 404
    assert user_client.get("/files/get/escape/secret.txt").status_code == 404


def test_robots_txt_is_plain_text(client):
    response = client.get("/robots.txt")

    assert response.mimetype == "text/plain"
    assert "Disallow: /" in response.get_data(as_text=True)


def test_logs_page_ignores_a_page_size_that_is_not_a_number(user_client):
    assert user_client.post("/logs", data={"perpage": "many"}).status_code == 200


def test_failed_api_key_attempts_are_rate_limited(client):
    def attempt():
        return client.get(
            "/api/status_server",
            headers={"X-API-Key": "pl_wrong"},
            environ_overrides={"REMOTE_ADDR": "203.0.113.9"},
        )

    assert {attempt().status_code for _ in range(100)} == {401}

    assert attempt().status_code == 429


def test_settings_mark_the_options_that_need_a_restart(user_client):
    html = user_client.get("/fragments/settings/core/webui").get_data(as_text=True)

    assert html.count(RESTART_HINT) == len(RESTART_ONLY_WEBUI_OPTIONS)


def test_settings_do_not_mark_options_of_other_sections(user_client):
    html = user_client.get("/fragments/settings/core/general").get_data(as_text=True)

    assert RESTART_HINT not in html


def test_flashgot_adds_the_package(pyload_core, client, click_n_load, monkeypatch):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flashgot",
        data={"package": "holiday", "urls": "http://example.com/a\nhttp://example.com/b"},
        headers={"Referer": f"{CLICK_N_LOAD_URL}/flashgot"},
    )

    assert response.status_code == 200
    assert added[0][:2] == ("holiday", ["http://example.com/a", "http://example.com/b"])


def test_click_n_load_answers_a_preflight_request_without_adding_anything(
    pyload_core, client, click_n_load, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    response = client.options(
        f"{CLICK_N_LOAD_URL}/flash/add", data={"package": "holiday", "urls": "http://example.com/a"}
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Methods"] == "OPTIONS, GET, POST"
    assert added == []


def test_flashgot_reads_urls_from_lines_ending_in_crlf(
    pyload_core, client, click_n_load, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    client.post(
        f"{CLICK_N_LOAD_URL}/flashgot",
        data={"package": "holiday", "urls": "http://example.com/a\r\nhttp://example.com/b\r\n"},
        headers={"Referer": f"{CLICK_N_LOAD_URL}/flashgot"},
    )

    assert added[0][1] == ["http://example.com/a", "http://example.com/b"]


def test_flashgot_does_not_start_the_package_when_autostart_is_not_a_number(
    pyload_core, client, click_n_load, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flashgot",
        data={"package": "holiday", "urls": "http://example.com/a", "autostart": "yes"},
        headers={"Referer": f"{CLICK_N_LOAD_URL}/flashgot"},
    )

    assert response.status_code == 200
    assert added[0][2] == Destination.COLLECTOR


def test_click_n_load_keeps_percent_encoded_urls(
    pyload_core, client, click_n_load, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )
    urls = ["http://example.com/file%20name.zip", "http://example.com/a%2Bb"]

    client.post(
        f"{CLICK_N_LOAD_URL}/flash/add",
        data={"package": "holiday", "urls": "\n".join(urls)},
    )

    assert added[0][1] == urls


def test_addcrypted2_reads_the_urls_without_blank_lines(
    pyload_core, client, click_n_load, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/addcrypted2",
        data={
            "package": "holiday",
            **encrypted_for_click_n_load("http://example.com/a\r\n\r\nhttp://example.com/b\r\n"),
        },
    )

    assert response.get_data(as_text=True) == "success\r\n"
    assert added[0][1] == ["http://example.com/a", "http://example.com/b"]


def test_addcrypted2_does_not_add_a_package_without_urls(
    pyload_core, client, click_n_load, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/addcrypted2",
        data={"package": "holiday", **encrypted_for_click_n_load("")},
    )

    assert response.get_data(as_text=True) == "failed no urls\r\n"
    assert added == []


def test_addcrypted_stores_the_container(
    pyload_core, client, click_n_load, storage_folder, monkeypatch
):
    added = []
    monkeypatch.setattr(
        pyload_core.api, "add_package", lambda *args: added.append(args)
    )

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/addcrypted",
        data={"package": "holiday", "crypted": "abc def"},
    )

    assert response.get_data(as_text=True) == "success\r\n"
    assert (storage_folder / "holiday.dlc").read_text() == "abc+def"
    assert added[0][:2] == ("holiday", [str(storage_folder / "holiday.dlc")])


def test_addcrypted_needs_a_package_name(client, click_n_load, storage_folder):
    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/addcrypted", data={"crypted": "abc def"}
    )

    assert response.status_code == 400
    assert list(storage_folder.iterdir()) == []


def test_addcrypted_refuses_a_package_name_that_gives_no_file_name(
    client, click_n_load, storage_folder
):
    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/addcrypted",
        data={"package": "日本語", "crypted": "abc def"},
    )

    assert response.status_code == 400
    assert list(storage_folder.iterdir()) == []


def test_addcrypted_creates_the_download_folder(
    pyload_core, client, click_n_load, storage_folder, monkeypatch
):
    monkeypatch.setattr(pyload_core.api, "add_package", lambda *args: 1)
    pyload_core.config.set("general", "storage_folder", str(storage_folder / "new"))

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/addcrypted",
        data={"package": "holiday", "crypted": "abc def"},
    )

    assert response.get_data(as_text=True) == "success\r\n"
    assert (storage_folder / "new" / "holiday.dlc").exists()


def test_click_n_load_sets_the_password_on_every_generated_package(
    pyload_core, client, click_n_load, monkeypatch
):
    passwords = {}
    monkeypatch.setattr(
        pyload_core.api, "generate_and_add_packages", lambda *args: [7, 8]
    )
    monkeypatch.setattr(
        pyload_core.api,
        "set_package_data",
        lambda package_id, data: passwords.update({package_id: data["password"]}),
    )

    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/add",
        data={"urls": "http://example.com/a\nhttp://example.org/b", "passwords": "secret"},
    )

    assert response.get_data(as_text=True) == "success\r\n"
    assert passwords == {7: "secret", 8: "secret"}


@pytest.mark.parametrize(
    "url, supported",
    [
        ("https://mega.nz/file/abcdefgh#ijklmnopqrstuvwxyz", "true"),
        ("http://example.com/file.bin", "false"),
    ],
)
def test_click_n_load_tells_whether_a_plugin_handles_the_url(
    client, click_n_load, url, supported
):
    response = client.post(
        f"{CLICK_N_LOAD_URL}/flash/checkSupportForUrl", data={"url": url}
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == supported


def test_app_is_served_under_the_path_prefix_only(app_under_path_prefix):
    client = Client(app_under_path_prefix)

    login_page = client.get("/pyload/login")
    assert login_page.status_code == 200
    assert 'href="/pyload/web/_themes/nova/css/app.css' in login_page.get_data(as_text=True)
    assert "Path=/pyload" in login_page.headers["Set-Cookie"]

    assert client.get("/login").status_code == 404


def test_click_n_load_stays_at_the_root_of_a_prefixed_app(
    app_under_path_prefix, click_n_load
):
    client = Client(app_under_path_prefix)

    def get(path):
        return client.get(
            path,
            base_url=CLICK_N_LOAD_URL,
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        )

    assert get("/jdcheck.js").status_code == 200
    assert get("/robots.txt").status_code == 404
