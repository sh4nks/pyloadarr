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
    response = user_client.get("/settings")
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


@pytest.mark.parametrize(
    "path",
    [
        "/fragments/status",
        "/fragments/downloads",
        "/fragments/packages/queue",
        "/fragments/packages/1/edit",
        "/fragments/captcha",
    ],
)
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
    [
        "/fragments/server/pause",
        "/fragments/downloads/1/abort",
        "/fragments/packages",
        "/fragments/packages/queue/delete",
        "/fragments/packages/queue/1/delete",
        "/fragments/packages/queue/files/1/delete",
        "/fragments/packages/1/edit",
        "/fragments/captcha",
    ],
)
def test_actions_send_anonymous_users_to_login(nova_theme, anonymous_client, path):
    response = anonymous_client.post(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


@pytest.fixture
def list_only_client(app, pyload_core):
    username = "nova_list_only"
    password = "nova_list_only_password"
    with app.app_context():
        pyload_core.api.add_user(username, password)
        pyload_core.api.set_user_permission(username, LIST_PERMISSION, USER_ROLE)
    client = app.test_client()
    client.post("/login", data={"username": username, "password": password})
    yield client
    with app.app_context():
        pyload_core.api.remove_user(username)


def test_actions_require_their_permission(nova_theme, list_only_client):
    client = list_only_client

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


COLLECTOR = "/fragments/packages/collector"
PACKAGE_LINKS = [
    "http://localhost/nova-a.bin",
    "http://localhost/nova-b.bin",
    "http://localhost/nova-c.bin",
]


@pytest.fixture
def add_collector_package(pyload_core):
    from pyload.core.datatypes.enums import Destination

    package_ids = []

    def add(name="nova <package>", links=PACKAGE_LINKS):
        package_ids.append(
            pyload_core.api.add_package(name, links, Destination.COLLECTOR)
        )
        return package_ids[-1]

    yield add
    pyload_core.api.delete_packages(package_ids)


@pytest.fixture
def package_id(add_collector_package):
    return add_collector_package()


def _link_ids(pyload_core, package_id):
    links = pyload_core.api.get_package_data(package_id).links
    return [link.fid for link in sorted(links, key=lambda link: link.order)]


def _collector_ids(pyload_core):
    packages = sorted(pyload_core.api.get_collector(), key=lambda pack: pack.order)
    return [package.pid for package in packages]


def _record_calls(monkeypatch, api, method_name):
    calls = []
    monkeypatch.setattr(api, method_name, lambda *args: calls.append(args))
    return calls


@pytest.mark.parametrize(
    "path, destination", [("/queue", "queue"), ("/collector", "collector")]
)
def test_package_pages_use_nova(nova_theme, user_client, path, destination):
    response = user_client.get(path)
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "bootstrap" not in html.lower()
    assert f'hx-get="/fragments/packages/{destination}"' in html
    assert 'hx-swap="morph:outerHTML"' in html
    assert "/web/_themes/nova/js/packages.js" in html
    assert '<dialog id="edit-package"' in html


def test_empty_queue_shows_empty_state(
    nova_theme, user_client, pyload_core, monkeypatch
):
    monkeypatch.setattr(pyload_core.api, "get_queue", lambda: [])

    html = user_client.get("/fragments/packages/queue").get_data(as_text=True)

    assert html.lstrip().startswith('<form id="packages"')
    assert 'class="empty"' in html
    assert "data-select-all" not in html


def test_packages_are_listed_collapsed(nova_theme, user_client, package_id):
    html = user_client.get("/collector").get_data(as_text=True)

    assert f'id="package-{package_id}"' in html
    assert "nova &lt;package&gt;" in html
    assert 'aria-expanded="false"' in html
    assert f'name="selected" value="{package_id}"' in html
    assert 'name="expanded"' not in html
    assert 'class="link"' not in html


def test_toggle_expands_and_collapses_a_package(
    nova_theme, user_client, pyload_core, package_id
):
    html = user_client.get(COLLECTOR, query_string={"toggle": package_id}).get_data(
        as_text=True
    )

    assert 'aria-expanded="true"' in html
    assert f'name="expanded" value="{package_id}"' in html
    link_ids = _link_ids(pyload_core, package_id)
    positions = [html.index(f'id="file-{link_id}"') for link_id in link_ids]
    assert len(link_ids) == 3
    assert positions == sorted(positions)
    assert 'href="http://localhost' not in html

    html = user_client.get(
        COLLECTOR, query_string={"expanded": package_id, "toggle": package_id}
    ).get_data(as_text=True)

    assert 'aria-expanded="false"' in html
    assert 'name="expanded"' not in html


def test_refresh_keeps_expanded_and_selected_packages(
    nova_theme, user_client, add_collector_package
):
    first = add_collector_package("nova first")
    second = add_collector_package("nova second")

    html = user_client.get(
        COLLECTOR, query_string={"expanded": first, "selected": [second, 987654]}
    ).get_data(as_text=True)

    assert f'name="expanded" value="{first}"' in html
    assert f'name="expanded" value="{second}"' not in html
    assert re.search(rf'name="selected" value="{second}"[^>]*checked', html)
    assert not re.search(rf'name="selected" value="{first}"[^>]*checked', html)
    assert "987654" not in html


@pytest.mark.parametrize(
    "action, method_name",
    [("restart", "restart_packages"), ("recheck", "recheck_packages")],
)
def test_package_action_calls_the_api(
    nova_theme, user_client, pyload_core, monkeypatch, package_id, action, method_name
):
    calls = _record_calls(monkeypatch, pyload_core.api, method_name)

    response = user_client.post(
        f"{COLLECTOR}/{package_id}/{action}", data={"selected": package_id}
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert calls == [([package_id],)]
    assert html.lstrip().startswith('<form id="packages"')
    assert re.search(rf'name="selected" value="{package_id}"[^>]*checked', html)
    assert json.loads(response.headers["HX-Trigger"])["showToast"]["level"] == "info"


def test_bulk_action_uses_selection_and_clears_it(
    nova_theme, user_client, pyload_core, monkeypatch, add_collector_package
):
    first = add_collector_package("nova first")
    second = add_collector_package("nova second")
    add_collector_package("nova third")
    calls = _record_calls(monkeypatch, pyload_core.api, "restart_packages")

    response = user_client.post(
        f"{COLLECTOR}/restart", data={"selected": [second, first]}
    )

    assert response.status_code == 200
    assert calls == [(sorted([first, second]),)]
    assert not re.search(
        r'name="selected" value="\d+"[^>]*checked', response.get_data(as_text=True)
    )


def test_move_package_to_queue(nova_theme, user_client, pyload_core, package_id):
    html = user_client.post(f"{COLLECTOR}/{package_id}/move").get_data(as_text=True)

    assert f'id="package-{package_id}"' not in html
    assert package_id not in _collector_ids(pyload_core)
    assert package_id in [package.pid for package in pyload_core.api.get_queue()]

    html = user_client.post(
        "/fragments/packages/queue/move", data={"selected": package_id}
    ).get_data(as_text=True)

    assert f'id="package-{package_id}"' not in html
    assert package_id in _collector_ids(pyload_core)


def test_delete_packages(nova_theme, user_client, pyload_core, add_collector_package):
    first = add_collector_package("nova first")
    second = add_collector_package("nova second")
    third = add_collector_package("nova third")

    user_client.post(f"{COLLECTOR}/{first}/delete")
    assert first not in _collector_ids(pyload_core)

    html = user_client.post(
        f"{COLLECTOR}/delete", data={"selected": [second, third]}
    ).get_data(as_text=True)

    assert not {second, third} & set(_collector_ids(pyload_core))
    assert f'id="package-{second}"' not in html


def test_reorder_packages(nova_theme, user_client, pyload_core, add_collector_package):
    first = add_collector_package("nova first")
    second = add_collector_package("nova second")
    third = add_collector_package("nova third")
    assert _collector_ids(pyload_core)[-3:] == [first, second, third]
    first_order = pyload_core.api.get_package_info(first).order

    html = user_client.post(
        f"{COLLECTOR}/{third}/order", data={"position": first_order}
    ).get_data(as_text=True)

    assert _collector_ids(pyload_core)[-3:] == [third, first, second]
    assert html.index(f'id="package-{third}"') < html.index(f'id="package-{first}"')
    assert (
        "HX-Trigger"
        not in user_client.post(
            f"{COLLECTOR}/{third}/order", data={"position": first_order}
        ).headers
    )


@pytest.mark.parametrize("data", [{}, {"position": "top"}, {"position": "-1"}])
def test_reorder_needs_a_position(nova_theme, user_client, package_id, data):
    response = user_client.post(f"{COLLECTOR}/{package_id}/order", data=data)

    assert response.status_code == 400


def test_reverse_links(nova_theme, user_client, pyload_core, package_id):
    before = _link_ids(pyload_core, package_id)

    response = user_client.post(f"{COLLECTOR}/{package_id}/reverse")

    assert response.status_code == 200
    assert _link_ids(pyload_core, package_id) == before[::-1]


def test_file_actions(nova_theme, user_client, pyload_core, monkeypatch, package_id):
    first, second, third = _link_ids(pyload_core, package_id)

    html = user_client.post(
        f"{COLLECTOR}/files/{third}/order",
        data={"position": 0, "expanded": package_id},
    ).get_data(as_text=True)
    assert _link_ids(pyload_core, package_id) == [third, first, second]
    assert html.index(f'id="file-{third}"') < html.index(f'id="file-{first}"')

    html = user_client.post(
        f"{COLLECTOR}/files/{first}/delete", data={"expanded": package_id}
    ).get_data(as_text=True)
    assert _link_ids(pyload_core, package_id) == [third, second]
    assert f'id="file-{first}"' not in html

    calls = _record_calls(monkeypatch, pyload_core.api, "restart_files")
    assert user_client.post(f"{COLLECTOR}/files/{second}/restart").status_code == 200
    assert calls == [([second],)]


@pytest.mark.parametrize(
    "action, method_name",
    [("delete-finished", "delete_finished"), ("restart-failed", "restart_failed")],
)
def test_list_actions_call_the_api(
    nova_theme, user_client, pyload_core, monkeypatch, action, method_name
):
    calls = _record_calls(monkeypatch, pyload_core.api, method_name)

    response = user_client.post(f"{COLLECTOR}/{action}")

    assert response.status_code == 200
    assert calls == [()]
    assert "showToast" in json.loads(response.headers["HX-Trigger"])


def test_edit_package(nova_theme, user_client, pyload_core, package_id):
    path = f"/fragments/packages/{package_id}/edit"

    response = user_client.get(path)
    html = response.get_data(as_text=True)
    assert json.loads(response.headers["HX-Trigger-After-Settle"]) == {
        "openDialog": {"id": "edit-package"}
    }
    assert f'hx-post="{path}"' in html
    assert 'value="nova &lt;package&gt;"' in html

    response = user_client.post(
        path, data={"name": "  ", "folder": "kept folder", "password": ""}
    )
    assert "HX-Trigger" not in response.headers
    assert 'class="notice notice-error"' in response.get_data(as_text=True)
    assert 'value="kept folder"' in response.get_data(as_text=True)

    response = user_client.post(
        path, data={"name": "nova renamed", "folder": "new/folder", "password": "pw"}
    )
    events = json.loads(response.headers["HX-Trigger"])
    assert events["closeDialog"] == {"id": "edit-package"}
    assert events["packagesChanged"] is True
    package = pyload_core.api.get_package_info(package_id)
    assert package.name == "nova renamed"
    assert package.folder == "new_folder"
    assert package.password == "pw"


def test_extract_is_hidden_without_the_addon(nova_theme, user_client, package_id):
    html = user_client.get(COLLECTOR, query_string={"toggle": package_id}).get_data(
        as_text=True
    )

    assert f'id="package-delete-{package_id}"' in html
    assert f'id="package-extract-{package_id}"' not in html
    assert user_client.post(f"{COLLECTOR}/{package_id}/extract").status_code == 404


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/fragments/packages/elsewhere"),
        ("post", "/fragments/packages/collector/1/explode"),
        ("post", "/fragments/packages/collector/explode"),
        ("post", "/fragments/packages/collector/files/1/explode"),
        ("get", "/fragments/packages/987654/edit"),
    ],
)
def test_unknown_package_routes_are_not_found(nova_theme, user_client, method, path):
    assert getattr(user_client, method)(path).status_code == 404


def test_package_actions_require_their_permission(
    nova_theme, list_only_client, package_id
):
    client = list_only_client

    html = client.get(COLLECTOR, query_string={"toggle": package_id}).get_data(
        as_text=True
    )
    assert f'id="package-toggle-{package_id}"' in html
    assert 'class="link"' in html
    assert "hx-post" not in html
    assert 'name="selected"' not in html
    assert "data-drag-handle" not in html

    for path in [
        f"{COLLECTOR}/delete",
        f"{COLLECTOR}/restart-failed",
        f"{COLLECTOR}/{package_id}/restart",
        f"{COLLECTOR}/{package_id}/order",
        f"{COLLECTOR}/files/1/delete",
        f"/fragments/packages/{package_id}/edit",
    ]:
        assert client.post(path).status_code == 403, path
    assert '<dialog id="edit-package"' not in client.get("/collector").get_data(
        as_text=True
    )


CAPTCHA_IMAGE = "data:image/png;base64,iVBORw0KGgo="


@pytest.fixture
def add_captcha(pyload_core):
    manager = pyload_core.captcha_manager
    tasks = []

    def add(result_type="textual", **params):
        params = {"plugin": "NovaHoster", "src": CAPTCHA_IMAGE, **params}
        task = manager.new_task("png", params, result_type)
        task.set_waiting(60)
        manager.tasks.append(task)
        tasks.append(task)
        return task

    yield add
    for task in tasks:
        manager.remove_task(task)


def _after_settle(response):
    return json.loads(response.headers["HX-Trigger-After-Settle"])


def test_layout_contains_captcha_dialog(nova_theme, user_client):
    html = user_client.get("/dashboard").get_data(as_text=True)

    assert '<dialog id="captcha"' in html
    assert "/web/_themes/nova/js/captcha.js" in html
    assert 'id="captcha-waiting"' not in html


def test_status_bar_offers_waiting_captcha(nova_theme, user_client, add_captcha):
    add_captcha()

    html = user_client.get("/fragments/status").get_data(as_text=True)

    assert 'id="captcha-waiting"' in html
    assert 'hx-get="/fragments/captcha"' in html
    assert 'hx-target="#captcha"' in html


def test_textual_captcha(nova_theme, user_client, pyload_core, add_captcha):
    task = add_captcha()

    response = user_client.get("/fragments/captcha")
    html = response.get_data(as_text=True)

    assert _after_settle(response) == {"openDialog": {"id": "captcha"}}
    assert f'src="{CAPTCHA_IMAGE}"' in html
    assert f'name="task_id" value="{task.id}"' in html
    assert 'name="result" autofocus' in html
    assert f'hx-get="/fragments/captcha?current={task.id}"' in html
    assert "NovaHoster" in html

    response = user_client.post(
        "/fragments/captcha", data={"task_id": task.id, "result": " x7Kq "}
    )

    assert task.result == "x7Kq"
    assert pyload_core.captcha_manager.get_task_by_id(task.id) is None
    events = json.loads(response.headers["HX-Trigger"])
    assert events["closeDialog"] == {"id": "captcha"}
    assert events["showToast"]["level"] == "info"
    assert response.get_data(as_text=True) == ""


def test_positional_captcha(nova_theme, user_client, add_captcha):
    task = add_captcha("positional")

    html = user_client.get("/fragments/captcha").get_data(as_text=True)
    assert "data-captcha-position" in html
    assert 'type="submit"' not in html

    user_client.post("/fragments/captcha", data={"task_id": task.id, "result": "12,34"})

    assert task.result == (12, 34)


@pytest.mark.parametrize("result_type", ["interactive", "invisible"])
def test_browser_captcha(nova_theme, user_client, add_captcha, result_type):
    params = {
        "url": "https://hoster.example/file?a=1&b=2",
        "sitekey": 'it\'s <a> "key"',
        "script": {"code": "return 1 < 2;", "signature": "abc"},
    }
    task = add_captcha(result_type, **params)

    html = user_client.get("/fragments/captcha").get_data(as_text=True)

    assert 'src="https://hoster.example/file?a=1&amp;b=2"' in html
    assert "data-captcha-frame" in html
    assert "/static/js/captcha-interactive.user.js" in html
    raw_params = re.search(r"data-captcha-params='([^']*)'", html).group(1)
    assert "<" not in raw_params
    assert json.loads(raw_params.replace("&#34;", '"'))["sitekey"] == params["sitekey"]

    result = json.dumps({"token": "solved"})
    user_client.post("/fragments/captcha", data={"task_id": task.id, "result": result})
    assert task.result == result


@pytest.mark.parametrize("url", ["javascript:alert(1)", "//hoster.example/x", ""])
def test_browser_captcha_only_frames_http_urls(
    nova_theme, user_client, add_captcha, url
):
    add_captcha("interactive", url=url)

    html = user_client.get("/fragments/captcha").get_data(as_text=True)

    assert "<iframe" not in html
    assert 'class="captcha-note"' in html


def test_captcha_without_task_closes_dialog(nova_theme, user_client):
    response = user_client.get("/fragments/captcha")

    assert response.get_data(as_text=True) == ""
    assert json.loads(response.headers["HX-Trigger"]) == {
        "closeDialog": {"id": "captcha"}
    }


def test_captcha_poll(nova_theme, user_client, pyload_core, add_captcha):
    first = add_captcha()
    path = f"/fragments/captcha?current={first.id}"

    response = user_client.get(path)
    assert response.status_code == 204
    assert "HX-Trigger" not in response.headers

    pyload_core.captcha_manager.remove_task(first)
    response = user_client.get(path)
    events = json.loads(response.headers["HX-Trigger"])
    assert events["closeDialog"] == {"id": "captcha"}
    assert "showToast" in events

    second = add_captcha()
    response = user_client.get(path)
    assert f'name="task_id" value="{second.id}"' in response.get_data(as_text=True)


def test_next_captcha_follows_a_solved_one(nova_theme, user_client, add_captcha):
    first = add_captcha()
    second = add_captcha("positional")

    response = user_client.post(
        "/fragments/captcha", data={"task_id": first.id, "result": "abc"}
    )

    assert first.result == "abc"
    assert _after_settle(response) == {"openDialog": {"id": "captcha"}}
    assert f'name="task_id" value="{second.id}"' in response.get_data(as_text=True)


def test_empty_captcha_result_is_not_submitted(nova_theme, user_client, add_captcha):
    task = add_captcha()

    response = user_client.post(
        "/fragments/captcha", data={"task_id": task.id, "result": "  "}
    )

    assert task.result is None
    assert f'name="task_id" value="{task.id}"' in response.get_data(as_text=True)
    assert (
        user_client.post("/fragments/captcha", data={"result": "x"}).status_code == 400
    )


def test_captcha_needs_status_permission(nova_theme, list_only_client, add_captcha):
    client = list_only_client
    task = add_captcha()

    assert client.get("/fragments/captcha").status_code == 403
    response = client.post(
        "/fragments/captcha", data={"task_id": task.id, "result": "x"}
    )
    assert response.status_code == 403
    assert task.result is None

    html = client.get("/dashboard").get_data(as_text=True)
    assert "data-captcha-waiting" in html
    assert 'id="captcha-waiting"' not in html
    assert '<dialog id="captcha"' not in html
