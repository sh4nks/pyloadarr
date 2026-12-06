import json
import os
import re

import pytest

SETTINGS_PERMISSION = 128
USER_ROLE = 1
DEFAULT_PASSWORD = "pyload"


def _events(response, header="HX-Trigger"):
    return json.loads(response.headers[header])


def _form_values(pyload_core, section, category="core", **changes):
    if category == "core":
        config = pyload_core.api.get_config_dict()
    else:
        config = pyload_core.api.get_plugin_config_dict()

    values = {}
    for name, option in config[section].items():
        if name in ("desc", "outline"):
            continue
        if option["type"] != "bool":
            values[name] = str(option["value"])
        elif option["value"]:
            values[name] = "on"
    values.update(changes)
    return {name: value for name, value in values.items() if value is not None}


@pytest.fixture
def restore_download_config(pyload_core):
    config = pyload_core.config
    original = {
        name: config.get("download", name)
        for name in ("max_downloads", "limit_speed", "skip_existing")
    }
    yield
    for name, value in original.items():
        config.set("download", name, value)


@pytest.fixture
def settings_only_client(app, pyload_core):
    username = "nova_settings_only"
    password = "nova_settings_only_password"
    with app.app_context():
        pyload_core.api.add_user(username, password)
        pyload_core.api.set_user_permission(username, SETTINGS_PERMISSION, USER_ROLE)
    client = app.test_client()
    client.post("/login", data={"username": username, "password": password})
    yield client
    with app.app_context():
        pyload_core.api.remove_user(username)


@pytest.fixture
def temporary_user(app, pyload_core):
    name = "nova_temporary"
    with app.app_context():
        pyload_core.api.add_user(name, "first password", USER_ROLE, 0)
    yield next(
        user
        for user in pyload_core.api.get_all_userdata().values()
        if user.name == name
    )
    with app.app_context():
        pyload_core.api.remove_user(name)


def _user_named(pyload_core, name):
    users = pyload_core.api.get_all_userdata().values()
    return next((user for user in users if user.name == name), None)


def test_settings_page_uses_nova(nova_theme, user_client):
    response = user_client.get("/settings")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "bootstrap" not in html.lower()
    assert "/web/_themes/nova/js/settings.js" in html
    for tab in ("general", "plugins", "accounts", "users"):
        assert f'href="/settings?tab={tab}"' in html
    assert re.search(r'href="/settings\?tab=general"\s+aria-current="page"', html)
    assert 'hx-get="/fragments/settings/core/download"' in html
    assert re.search(
        r'id="config-pane"[^>]*hx-get="/fragments/settings/core/[a-z]+"[^>]*hx-trigger="load"',
        html,
    )
    assert 'id="restart-pyload"' in html
    assert 'id="quit-pyload"' in html
    assert '<dialog id="settings-dialog"' in html
    assert 'data-browse-url="/fragments/paths"' in html


@pytest.mark.parametrize(
    "tab, marker",
    [
        ("plugins", 'data-menu-filter="#plugin-menu"'),
        ("accounts", 'hx-get="/fragments/accounts"'),
        ("users", 'hx-get="/fragments/users"'),
        ("nonsense", 'id="config-pane"'),
    ],
)
def test_settings_tabs(nova_theme, user_client, tab, marker):
    html = user_client.get("/settings", query_string={"tab": tab}).get_data(
        as_text=True
    )

    assert marker in html


def test_plugins_tab_lists_plugin_sections(nova_theme, user_client, pyload_core):
    plugin = sorted(pyload_core.api.get_plugin_config_dict())[0]

    html = user_client.get("/settings?tab=plugins").get_data(as_text=True)

    assert f'hx-get="/fragments/settings/plugin/{plugin}"' in html


def test_config_section_renders_controls_by_type(nova_theme, user_client):
    download = user_client.get("/fragments/settings/core/download").get_data(
        as_text=True
    )
    general = user_client.get("/fragments/settings/core/general").get_data(as_text=True)
    webui = user_client.get("/fragments/settings/core/webui").get_data(as_text=True)

    assert download.lstrip().startswith('<form id="config-form"')
    assert 'hx-post="/fragments/settings/core/download"' in download
    assert re.search(r'type="number" id="option-max_downloads"', download)
    assert re.search(r'type="checkbox" id="option-limit_speed"', download)
    assert (
        'data-browse-for="folder" data-browse-input="option-storage_folder"' in general
    )
    assert re.search(r"<option selected>nova</option>", webui)
    assert "<html" not in download


def test_plugin_config_section(nova_theme, user_client, pyload_core):
    plugin = sorted(pyload_core.api.get_plugin_config_dict())[0]

    response = user_client.get(f"/fragments/settings/plugin/{plugin}")

    assert response.status_code == 200
    assert f'hx-post="/fragments/settings/plugin/{plugin}"' in response.get_data(
        as_text=True
    )


@pytest.mark.parametrize(
    "path",
    ["/fragments/settings/core/nonsense", "/fragments/settings/elsewhere/download"],
)
def test_unknown_config_section_is_not_found(nova_theme, user_client, path):
    assert user_client.get(path).status_code == 404
    assert user_client.post(path).status_code == 404


def test_save_config_section(
    nova_theme, user_client, pyload_core, restore_download_config
):
    config = pyload_core.config
    config.set("download", "limit_speed", True)
    config.set("download", "skip_existing", False)
    data = _form_values(
        pyload_core,
        "download",
        max_downloads="7",
        limit_speed=None,
        skip_existing="on",
    )

    response = user_client.post("/fragments/settings/core/download", data=data)
    html = response.get_data(as_text=True)

    assert config.get("download", "max_downloads") == 7
    assert config.get("download", "limit_speed") is False
    assert config.get("download", "skip_existing") is True
    assert _events(response)["showToast"]["level"] == "info"
    assert re.search(r'id="option-max_downloads"[^>]*value="7"', html)
    assert 'class="notice notice-error"' not in html


def test_rejected_config_value_is_reported(
    nova_theme, user_client, pyload_core, restore_download_config
):
    before = pyload_core.config.get("download", "max_downloads")
    data = _form_values(pyload_core, "download", max_downloads="many")

    response = user_client.post("/fragments/settings/core/download", data=data)
    html = response.get_data(as_text=True)

    assert pyload_core.config.get("download", "max_downloads") == before
    assert "HX-Trigger" not in response.headers
    assert 'class="notice notice-error"' in html
    assert re.search(rf'id="option-max_downloads"[^>]*value="{before}"', html)


def test_path_chooser_lists_folders(nova_theme, user_client, tmp_path):
    (tmp_path / "Movies").mkdir()
    (tmp_path / "archive <1>").mkdir()
    (tmp_path / "notes.txt").write_text("x")

    response = user_client.get(
        "/fragments/paths", query_string={"kind": "folder", "path": str(tmp_path)}
    )
    html = response.get_data(as_text=True)

    assert _events(response, "HX-Trigger-After-Settle") == {
        "openDialog": {"id": "path-chooser"}
    }
    assert f'data-choose-path="{tmp_path}"' in html
    assert ">Movies</button>" in html
    assert "archive &lt;1&gt;" in html
    assert "notes.txt" not in html
    assert html.index("archive") < html.index("Movies")
    assert f"path={tmp_path.parent}&#34;".replace("&#34;", '"') in html.replace(
        "%2F", "/"
    )


def test_path_chooser_offers_files(nova_theme, user_client, tmp_path):
    (tmp_path / "cert.pem").write_text("x")

    html = user_client.get(
        "/fragments/paths", query_string={"kind": "file", "path": str(tmp_path)}
    ).get_data(as_text=True)

    assert f'data-choose-path="{tmp_path / "cert.pem"}"' in html
    assert f'data-choose-path="{tmp_path}"' not in html


def test_path_chooser_starts_at_nearest_existing_folder(
    nova_theme, user_client, tmp_path
):
    (tmp_path / "cert.pem").write_text("x")

    for start in (tmp_path / "missing" / "deeper", tmp_path / "cert.pem"):
        html = user_client.get(
            "/fragments/paths", query_string={"kind": "folder", "path": str(start)}
        ).get_data(as_text=True)
        assert f'data-choose-path="{tmp_path}"' in html

    html = user_client.get("/fragments/paths?kind=folder").get_data(as_text=True)
    assert re.search(r'data-choose-path="/[^"]*"', html)
    assert user_client.get("/fragments/paths?kind=socket").status_code == 400


def _fake_accounts(monkeypatch, pyload_core):
    from pyload.core.datatypes.data import AccountInfo

    accounts = [
        AccountInfo(
            type="MegaCoNz",
            login="me@example.org",
            valid=True,
            premium=True,
            validuntil=-1,
            trafficleft=5 * 1024**3,
            options={"time": ["0:00-6:00"], "limit_dl": ["3"]},
        ),
        AccountInfo(type="AlldebridCom", login='odd "name"', valid=False),
    ]
    refreshes = []

    def get_accounts(refresh):
        refreshes.append(refresh)
        return accounts

    monkeypatch.setattr(pyload_core.api, "get_accounts", get_accounts)
    return refreshes


def _record_calls(monkeypatch, api, method_name):
    calls = []
    monkeypatch.setattr(api, method_name, lambda *args: calls.append(args))
    return calls


def test_accounts_list(nova_theme, user_client, pyload_core, monkeypatch):
    refreshes = _fake_accounts(monkeypatch, pyload_core)

    html = user_client.get("/fragments/accounts").get_data(as_text=True)

    assert html.index("AlldebridCom") < html.index("MegaCoNz")
    assert "me@example.org" in html
    assert "5.00 GiB" in html
    assert 'name="time" size="11" value="0:00-6:00"' in html
    assert 'name="limit_dl" size="3" inputmode="numeric" value="3"' in html
    assert "odd &#34;name&#34;" in html
    assert 'class="badge badge-danger"' in html
    assert refreshes == [False]

    user_client.get("/fragments/accounts?refresh=1")
    assert refreshes == [False, True]


def test_accounts_empty_state(nova_theme, user_client, pyload_core, monkeypatch):
    monkeypatch.setattr(pyload_core.api, "get_accounts", lambda refresh: [])

    html = user_client.get("/fragments/accounts").get_data(as_text=True)

    assert 'class="empty"' in html
    assert 'id="account-add"' in html


def test_add_account(nova_theme, user_client, pyload_core, monkeypatch):
    account_type = sorted(pyload_core.api.get_account_types())[0]
    calls = _record_calls(monkeypatch, pyload_core.api, "update_account")

    response = user_client.get("/fragments/accounts/new")
    assert _events(response, "HX-Trigger-After-Settle") == {
        "openDialog": {"id": "settings-dialog"}
    }
    assert f"<option >{account_type}</option>" in response.get_data(as_text=True)

    response = user_client.post(
        "/fragments/accounts",
        data={"type": account_type, "login": " ", "password": "x"},
    )
    assert calls == []
    assert 'class="notice notice-error"' in response.get_data(as_text=True)
    assert f"<option selected>{account_type}</option>" in response.get_data(
        as_text=True
    )

    response = user_client.post(
        "/fragments/accounts",
        data={"type": account_type, "login": " me@example.org ", "password": "secret"},
    )
    assert calls == [(account_type, "me@example.org", "secret")]
    events = _events(response)
    assert events["closeDialog"] == {"id": "settings-dialog"}
    assert events["accountsChanged"] is True

    response = user_client.post(
        "/fragments/accounts", data={"type": "NoSuchHoster", "login": "me"}
    )
    assert 'class="notice notice-error"' in response.get_data(as_text=True)


def test_update_accounts_only_sends_changes(
    nova_theme, user_client, pyload_core, monkeypatch
):
    _fake_accounts(monkeypatch, pyload_core)
    calls = _record_calls(monkeypatch, pyload_core.api, "update_account")

    response = user_client.post(
        "/fragments/accounts/update",
        data={
            "type": ["AlldebridCom", "MegaCoNz", "Other"],
            "login": ["first", "second", "third"],
            "password": ["new secret", "", ""],
            "time": ["", "1:00-2:00", "nonsense"],
            "limit_dl": ["x", "4", ""],
        },
    )

    assert response.status_code == 200
    assert calls == [
        ("AlldebridCom", "first", "new secret", {}),
        ("MegaCoNz", "second", None, {"time": ["1:00-2:00"], "limit_dl": ["4"]}),
    ]
    assert "showToast" in _events(response)

    response = user_client.post(
        "/fragments/accounts/update", data={"type": ["A", "B"], "login": ["only one"]}
    )
    assert response.status_code == 400


def test_delete_account(nova_theme, user_client, pyload_core, monkeypatch):
    _fake_accounts(monkeypatch, pyload_core)
    calls = _record_calls(monkeypatch, pyload_core.api, "remove_account")

    response = user_client.post(
        "/fragments/accounts/delete",
        data={"delete_type": "MegaCoNz", "delete_login": "me@example.org"},
    )

    assert response.status_code == 200
    assert calls == [("MegaCoNz", "me@example.org")]


def test_users_list(nova_theme, user_client, temporary_user):
    html = user_client.get("/fragments/users").get_data(as_text=True)

    assert f'id="user-{temporary_user.id}"' in html
    assert f'id="user-delete-{temporary_user.id}"' in html
    assert "nova_temporary" in html
    own_card = html[html.index(">pyload</h2>") :].split("</form>")[0]
    assert 'name="admin" checked disabled' in own_card
    assert "user-delete-" not in own_card
    assert 'name="perms" value="SETTINGS"' in html


def test_add_user(nova_theme, app, user_client, pyload_core):
    name = "nova_added"
    try:
        response = user_client.get("/fragments/users/new")
        assert 'hx-post="/fragments/users"' in response.get_data(as_text=True)

        data = {
            "name": name,
            "password": "one",
            "password_repeat": "two",
            "perms": "ADD",
        }
        response = user_client.post("/fragments/users", data=data)
        html = response.get_data(as_text=True)
        assert _user_named(pyload_core, name) is None
        assert 'class="notice notice-error"' in html
        assert f'value="{name}"' in html
        assert re.search(r'value="ADD" checked', html)

        data = {
            "name": name,
            "password": "one",
            "password_repeat": "one",
            "perms": ["ADD", "LIST"],
        }
        response = user_client.post("/fragments/users", data=data)
        events = _events(response)
        assert events["closeDialog"] == {"id": "settings-dialog"}
        assert events["usersChanged"] is True
        created = _user_named(pyload_core, name)
        assert created.role == USER_ROLE
        assert created.permission == 1 | 16

        response = user_client.post("/fragments/users", data=data)
        assert 'class="notice notice-error"' in response.get_data(as_text=True)

        response = user_client.post(
            "/fragments/users", data={"name": " ", "password": "", "admin": "on"}
        )
        assert response.get_data(as_text=True).count('class="notice notice-error"') == 2
    finally:
        with app.app_context():
            pyload_core.api.remove_user(name)


def test_set_user_permissions(nova_theme, user_client, pyload_core, temporary_user):
    path = f"/fragments/users/{temporary_user.id}/permissions"

    response = user_client.post(path, data={"perms": ["LIST", "MODIFY", "BOGUS"]})
    updated = _user_named(pyload_core, temporary_user.name)
    assert updated.permission == 16 | 32
    assert updated.role == USER_ROLE
    assert "showToast" in _events(response)
    assert re.search(r'value="MODIFY" checked', response.get_data(as_text=True))

    user_client.post(path, data={"admin": "on"})
    updated = _user_named(pyload_core, temporary_user.name)
    assert updated.role == 0
    assert updated.permission == 0


def test_admin_cannot_demote_or_delete_themself(nova_theme, user_client, pyload_core):
    own = _user_named(pyload_core, "pyload")

    response = user_client.post(f"/fragments/users/{own.id}/permissions", data={})
    assert response.status_code == 200
    assert _user_named(pyload_core, "pyload").role == 0

    assert user_client.post(f"/fragments/users/{own.id}/delete").status_code == 403
    assert _user_named(pyload_core, "pyload") is not None
    assert user_client.get("/fragments/users").status_code == 200


def test_delete_user(nova_theme, user_client, pyload_core, temporary_user):
    response = user_client.post(f"/fragments/users/{temporary_user.id}/delete")

    assert response.status_code == 200
    assert _user_named(pyload_core, temporary_user.name) is None
    assert "nova_temporary" not in response.get_data(as_text=True)
    assert user_client.post("/fragments/users/987654/delete").status_code == 404


def test_change_password(nova_theme, user_client, pyload_core, temporary_user):
    path = f"/fragments/users/{temporary_user.id}/password"
    api = pyload_core.api

    response = user_client.get(path)
    assert f'hx-post="{path}"' in response.get_data(as_text=True)
    assert "nova_temporary" in response.get_data(as_text=True)

    attempts = [
        ("first password", "new", "different"),
        ("first password", "", ""),
        ("wrong password", "new", "new"),
    ]
    for current, new, repeat in attempts:
        response = user_client.post(
            path,
            data={
                "current_password": current,
                "new_password": new,
                "new_password_repeat": repeat,
            },
        )
        assert 'class="notice notice-error"' in response.get_data(as_text=True)
        assert "HX-Trigger" not in response.headers
    assert api.check_auth(temporary_user.name, "first password")

    response = user_client.post(
        path,
        data={
            "current_password": "first password",
            "new_password": "second password",
            "new_password_repeat": "second password",
        },
    )
    assert _events(response)["closeDialog"] == {"id": "settings-dialog"}
    assert api.check_auth(temporary_user.name, "second password")
    assert not api.check_auth(temporary_user.name, "first password")


def test_api_keys(nova_theme, user_client, pyload_core, temporary_user):
    path = f"/fragments/users/{temporary_user.id}/apikeys"
    api = pyload_core.api

    response = user_client.get(path)
    assert _events(response, "HX-Trigger-After-Settle") == {
        "openDialog": {"id": "settings-dialog"}
    }
    assert 'id="new-apikey"' not in response.get_data(as_text=True)

    response = user_client.post(path, data={"name": "phone", "password": "wrong"})
    assert 'class="notice notice-error"' in response.get_data(as_text=True)
    assert 'value="phone"' in response.get_data(as_text=True)
    response = user_client.post(path, data={"name": " ", "password": "first password"})
    assert 'class="notice notice-error"' in response.get_data(as_text=True)
    assert api.get_apikeys(temporary_user.name)["data"] == []

    expires = 4102444800000
    response = user_client.post(
        path,
        data={"name": "phone <1>", "password": "first password", "expires": expires},
    )
    html = response.get_data(as_text=True)
    key = re.search(r'id="new-apikey"[^>]*value="(pl_[^"]+)"', html).group(1)
    assert api.check_apikey(key)["data"]["name"] == "phone <1>"
    assert "phone &lt;1&gt;" in html
    (stored,) = api.get_apikeys(temporary_user.name)["data"]
    assert stored["expires_at"] == expires
    assert "2100-01-0" in html

    html = user_client.get(path).get_data(as_text=True)
    assert key not in html
    assert f'id="apikey-delete-{stored["id"]}"' in html

    response = user_client.post(f"{path}/{stored['id']}/delete")
    assert api.get_apikeys(temporary_user.name)["data"] == []
    assert "apikey-delete-" not in response.get_data(as_text=True)


@pytest.mark.parametrize(
    "action, method_name", [("restart", "restart"), ("quit", "kill")]
)
def test_restart_and_quit_call_the_api(
    nova_theme, user_client, pyload_core, monkeypatch, action, method_name
):
    calls = _record_calls(monkeypatch, pyload_core.api, method_name)

    response = user_client.post(f"/fragments/server/{action}")

    assert response.status_code == 200
    assert calls == [()]
    assert _events(response)["showToast"]["level"] == "info"


ADMIN_ONLY_REQUESTS = [
    ("get", "/fragments/users"),
    ("get", "/fragments/users/new"),
    ("post", "/fragments/users"),
    ("post", "/fragments/users/1/permissions"),
    ("post", "/fragments/users/1/delete"),
    ("get", "/fragments/users/1/password"),
    ("post", "/fragments/users/1/password"),
    ("get", "/fragments/users/1/apikeys"),
    ("post", "/fragments/users/1/apikeys"),
    ("post", "/fragments/users/1/apikeys/1/delete"),
    ("post", "/fragments/server/restart"),
    ("post", "/fragments/server/quit"),
]
ACCOUNT_REQUESTS = [
    ("get", "/fragments/accounts"),
    ("get", "/fragments/accounts/new"),
    ("post", "/fragments/accounts"),
    ("post", "/fragments/accounts/update"),
    ("post", "/fragments/accounts/delete"),
]
SETTINGS_REQUESTS = [
    ("get", "/fragments/settings/core/download"),
    ("post", "/fragments/settings/core/download"),
    ("get", "/fragments/paths?kind=folder"),
]


@pytest.mark.parametrize(
    "method, path", ADMIN_ONLY_REQUESTS + ACCOUNT_REQUESTS + SETTINGS_REQUESTS
)
def test_settings_fragments_send_anonymous_users_to_login(
    nova_theme, anonymous_client, method, path
):
    response = getattr(anonymous_client, method)(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_settings_permission_does_not_reach_users_or_accounts(
    nova_theme, settings_only_client, pyload_core
):
    client = settings_only_client
    before = pyload_core.api.get_all_userdata()

    for method, path in ADMIN_ONLY_REQUESTS + ACCOUNT_REQUESTS:
        if "/server/" in path:
            continue
        assert getattr(client, method)(path).status_code == 403, path
    assert pyload_core.api.get_all_userdata() == before
    assert client.get("/fragments/settings/core/download").status_code == 200

    html = client.get("/settings?tab=users").get_data(as_text=True)
    assert 'href="/settings?tab=plugins"' in html
    assert 'href="/settings?tab=accounts"' not in html
    assert 'href="/settings?tab=users"' not in html
    assert 'id="users"' not in html
    assert 'id="config-pane"' in html
    assert 'id="restart-pyload"' not in html


def test_list_permission_does_not_reach_settings(nova_theme, list_only_client):
    for method, path in SETTINGS_REQUESTS + ADMIN_ONLY_REQUESTS:
        response = getattr(list_only_client, method)(path)
        assert response.status_code == 403, path
