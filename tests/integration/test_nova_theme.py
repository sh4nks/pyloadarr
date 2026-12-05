import io
import json
import os
import re

import pytest

USERNAME = "pyload"
PASSWORD = "pyload"
LIST_PERMISSION = 16
USER_ROLE = 1


@pytest.fixture
def nova_theme(pyload_core):
    original_theme = pyload_core.config.get("webui", "theme")
    pyload_core.config.set("webui", "theme", "nova")
    yield
    pyload_core.config.set("webui", "theme", original_theme)


@pytest.fixture
def anonymous_client(app):
    app.config.update({"WTF_CSRF_ENABLED": False})
    return app.test_client()


@pytest.fixture(scope="module")
def user_client(app):
    app.config.update({"WTF_CSRF_ENABLED": False})
    client = app.test_client()
    response = client.post("/login", data={"username": USERNAME, "password": PASSWORD})
    assert response.status_code == 302
    return client


def test_login_page_uses_nova_assets(nova_theme, anonymous_client):
    response = anonymous_client.get("/login")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert "/web/_themes/nova/vendor/htmx/htmx.min.js" in html
    assert "/web/_themes/nova/vendor/idiomorph/idiomorph-ext.min.js" in html
    assert "jquery" not in html.lower()
    assert 'name="username"' in html
    assert 'name="password"' in html


def test_login_page_hides_navigation_for_anonymous_users(nova_theme, anonymous_client):
    html = anonymous_client.get("/login").get_data(as_text=True)

    assert 'class="site-nav"' not in html
    assert 'id="status"' not in html


def test_failed_login_shows_error(nova_theme, anonymous_client):
    response = anonymous_client.post(
        "/login", data={"username": USERNAME, "password": "wrong password"}
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "notice-error" in html


def test_static_files_are_served(nova_theme, anonymous_client):
    for path in (
        "css/app.css",
        "js/app.js",
        "vendor/htmx/htmx.min.js",
        "img/favicon.ico",
    ):
        response = anonymous_client.get(f"/web/_themes/nova/{path}")
        assert response.status_code == 200, path


def test_dashboard_renders_layout_and_polling_fragments(nova_theme, user_client):
    response = user_client.get("/dashboard")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'class="site-nav"' in html
    assert 'href="/dashboard" aria-current="page"' in html
    assert 'hx-get="/fragments/status"' in html
    assert 'hx-get="/fragments/downloads"' in html
    assert "X-CSRFToken" in html
    assert "bootstrap" not in html.lower()


def test_page_missing_in_nova_is_rendered_by_fallback_theme(nova_theme, user_client):
    response = user_client.get("/queue")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/modern/vendor/Bootstrap/css/bootstrap.min.css" in html
    assert "/web/_themes/nova/" not in html


def test_old_theme_script_templates_still_render(nova_theme, user_client):
    response = user_client.get("/web/js/base.js")

    assert response.status_code == 200
    assert "/json/status" in response.get_data(as_text=True)


def test_status_fragment(nova_theme, user_client):
    response = user_client.get("/fragments/status")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.lstrip().startswith('<section id="status"')
    assert 'hx-swap="morph:outerHTML"' in html
    assert "<html" not in html


def test_downloads_fragment_shows_empty_state(nova_theme, user_client):
    response = user_client.get("/fragments/downloads")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.lstrip().startswith('<section id="downloads"')
    assert 'class="empty"' in html


@pytest.mark.parametrize("path", ["/fragments/status", "/fragments/downloads"])
def test_fragments_send_anonymous_users_to_login(nova_theme, anonymous_client, path):
    response = anonymous_client.get(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_error_page(nova_theme, user_client):
    response = user_client.get("/this-page-does-not-exist")
    html = response.get_data(as_text=True)

    assert response.status_code == 404
    assert "/web/_themes/nova/css/app.css" in html
    assert "Error 404" in html


def test_logout_page(nova_theme, app):
    app.config.update({"WTF_CSRF_ENABLED": False})
    client = app.test_client()
    client.post("/login", data={"username": USERNAME, "password": PASSWORD})

    response = client.get("/logout")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert client.get("/fragments/status").status_code == 401


def test_modern_theme_is_unchanged(anonymous_client):
    html = anonymous_client.get("/login").get_data(as_text=True)

    assert "/web/_themes/modern/vendor/Bootstrap/css/bootstrap.min.css" in html
    assert "/web/_themes/nova/" not in html


def test_downloads_fragment_lists_active_downloads(
    nova_theme, user_client, pyload_core, monkeypatch
):
    from pyload.core.datatypes.data import DownloadInfo
    from pyload.core.datatypes.enums import DownloadStatus

    download = DownloadInfo(
        fid=1,
        name="Ünïcode <file>.zip",
        speed=2048,
        eta=60,
        format_eta="00:01:00",
        bleft=1024,
        size=4096,
        format_size="4.00 KiB",
        percent=75,
        status=DownloadStatus.DOWNLOADING,
        statusmsg="downloading",
        format_wait="00:00:00",
        wait_until=0,
        package_id=1,
        package_name="My package",
        plugin="MegaCoNz",
        info="",
    )
    monkeypatch.setattr(pyload_core.api, "status_downloads", lambda: [download])

    html = user_client.get("/fragments/downloads").get_data(as_text=True)

    assert "Ünïcode &lt;file&gt;.zip" in html
    assert '<progress class="download-progress" max="100" value="75">' in html
    assert "2.00 KiB/s" in html
    assert "My package" in html
    assert 'class="empty"' not in html


def test_pause_and_resume(nova_theme, user_client, pyload_core):
    html = user_client.post("/fragments/server/pause").get_data(as_text=True)

    assert pyload_core.thread_manager.pause is True
    assert html.lstrip().startswith('<section id="status"')
    assert 'id="server-resume"' in html
    assert 'id="server-pause"' not in html

    html = user_client.post("/fragments/server/resume").get_data(as_text=True)

    assert pyload_core.thread_manager.pause is False
    assert 'id="server-pause"' in html


@pytest.mark.parametrize(
    "action, section",
    [("toggle-reconnect", "reconnect"), ("toggle-proxy", "proxy")],
)
def test_toggles_flip_the_setting(
    nova_theme, user_client, pyload_core, action, section
):
    original = pyload_core.config.get(section, "enabled")

    user_client.post(f"/fragments/server/{action}")
    assert pyload_core.config.get(section, "enabled") is not original

    user_client.post(f"/fragments/server/{action}")
    assert pyload_core.config.get(section, "enabled") is original


def test_stop_calls_the_api(nova_theme, user_client, pyload_core, monkeypatch):
    calls = []
    monkeypatch.setattr(
        pyload_core.api, "stop_all_downloads", lambda: calls.append("stop")
    )

    response = user_client.post("/fragments/server/stop")

    assert response.status_code == 200
    assert calls == ["stop"]


def test_unknown_server_action_is_not_found(nova_theme, user_client):
    assert user_client.post("/fragments/server/shutdown").status_code == 404


def test_server_actions_reject_get(nova_theme, user_client):
    assert user_client.get("/fragments/server/pause").status_code == 405


def test_abort_download_calls_the_api(
    nova_theme, user_client, pyload_core, monkeypatch
):
    aborted = []
    monkeypatch.setattr(pyload_core.api, "stop_downloads", aborted.append)

    response = user_client.post("/fragments/downloads/42/abort")

    assert response.status_code == 200
    assert aborted == [[42]]
    assert (
        response.get_data(as_text=True).lstrip().startswith('<section id="downloads"')
    )


@pytest.mark.parametrize(
    "path",
    ["/fragments/server/pause", "/fragments/downloads/1/abort", "/fragments/packages"],
)
def test_actions_send_anonymous_users_to_login(nova_theme, anonymous_client, path):
    response = anonymous_client.post(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_actions_require_their_permission(nova_theme, app, pyload_core):
    username = "nova_list_only"
    password = "nova_list_only_password"
    with app.app_context():
        pyload_core.api.add_user(username, password)
        pyload_core.api.set_user_permission(username, LIST_PERMISSION, USER_ROLE)
    try:
        client = app.test_client()
        client.post("/login", data={"username": username, "password": password})

        assert client.get("/fragments/status").status_code == 200
        assert client.post("/fragments/server/pause").status_code == 403
        assert client.post("/fragments/server/stop").status_code == 403
        assert client.post("/fragments/downloads/1/abort").status_code == 403
        assert (
            client.post(
                "/fragments/packages", data={"name": "x", "links": "http://x"}
            ).status_code
            == 403
        )

        html = client.get("/dashboard").get_data(as_text=True)
        assert 'id="server-pause"' not in html
        assert 'data-open-dialog="add-package"' not in html
        assert 'id="add-package"' not in html
    finally:
        with app.app_context():
            pyload_core.api.remove_user(username)


def test_dashboard_contains_add_package_dialog(nova_theme, user_client):
    html = user_client.get("/dashboard").get_data(as_text=True)

    assert 'data-open-dialog="add-package"' in html
    assert '<dialog id="add-package"' in html
    assert 'hx-post="/fragments/packages"' in html
    assert 'hx-encoding="multipart/form-data"' in html


def _packages_named(pyload_core, name):
    packages = pyload_core.api.get_queue() + pyload_core.api.get_collector()
    return [package for package in packages if package.name == name]


def test_add_package_to_queue(nova_theme, user_client, pyload_core):
    name = "nova add package test"
    response = user_client.post(
        "/fragments/packages",
        data={
            "name": name,
            "links": "http://localhost/one.bin\n\n  http://localhost/two.bin  \n",
            "password": "secret",
            "destination": "queue",
        },
    )
    try:
        assert response.status_code == 200
        events = json.loads(response.headers["HX-Trigger"])
        assert events["closeDialog"] == {"id": "add-package"}
        assert events["showToast"]["level"] == "info"
        assert 'class="notice notice-error"' not in response.get_data(as_text=True)

        (package,) = _packages_named(pyload_core, name)
        data = pyload_core.api.get_package_data(package.pid)
        assert data.dest == 1
        assert data.password == "secret"
        assert [link.url for link in data.links] == [
            "http://localhost/one.bin",
            "http://localhost/two.bin",
        ]
    finally:
        pyload_core.api.delete_packages(
            [p.pid for p in _packages_named(pyload_core, name)]
        )


def test_add_package_to_collector(nova_theme, user_client, pyload_core):
    name = "nova collector test"
    user_client.post(
        "/fragments/packages",
        data={
            "name": name,
            "links": "http://localhost/one.bin",
            "destination": "collector",
        },
    )
    try:
        (package,) = _packages_named(pyload_core, name)
        assert pyload_core.api.get_package_data(package.pid).dest == 0
    finally:
        pyload_core.api.delete_packages(
            [p.pid for p in _packages_named(pyload_core, name)]
        )


def test_add_package_with_container_uses_file_name(
    nova_theme, user_client, pyload_core
):
    filename = "nova_container_test.dlc"
    response = user_client.post(
        "/fragments/packages",
        data={
            "name": "",
            "links": "",
            "container": (io.BytesIO(b"not a real container"), filename),
        },
        content_type="multipart/form-data",
    )
    try:
        assert response.status_code == 200
        assert "HX-Trigger" in response.headers

        (package,) = _packages_named(pyload_core, filename)
        (link,) = pyload_core.api.get_package_data(package.pid).links
        assert link.url.endswith(os.path.join("upload", filename))
        assert os.path.isfile(link.url)
    finally:
        pyload_core.api.delete_packages(
            [p.pid for p in _packages_named(pyload_core, filename)]
        )


@pytest.mark.parametrize(
    "data, kept_value",
    [
        ({"name": "only a name", "links": ""}, "only a name"),
        (
            {"name": "", "links": "http://localhost/keep-me.bin"},
            "http://localhost/keep-me.bin",
        ),
    ],
)
def test_add_package_validation_keeps_input(
    nova_theme, user_client, pyload_core, data, kept_value
):
    before = len(pyload_core.api.get_queue())

    response = user_client.post("/fragments/packages", data=data)
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "HX-Trigger" not in response.headers
    assert 'class="notice notice-error"' in html
    assert kept_value in html
    assert len(pyload_core.api.get_queue()) == before


def test_post_needs_csrf_token_from_page(nova_theme, app, user_client):
    app.config.update({"WTF_CSRF_ENABLED": True})
    try:
        html = user_client.get("/dashboard").get_data(as_text=True)
        token = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
        assert f'"X-CSRFToken": "{token}"' in html

        assert user_client.post("/fragments/server/resume").status_code == 400
        response = user_client.post(
            "/fragments/server/resume", headers={"X-CSRFToken": token}
        )
        assert response.status_code == 200
    finally:
        app.config.update({"WTF_CSRF_ENABLED": False})
