import pytest

USERNAME = "pyload"
PASSWORD = "pyload"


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
