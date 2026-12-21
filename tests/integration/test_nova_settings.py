import json
import os
import re
from html import unescape
from types import SimpleNamespace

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
def restore_proxy_type(pyload_core):
    original = pyload_core.config.get("proxy", "type")
    yield
    pyload_core.config.set("proxy", "type", original)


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


def test_settings_page_uses_nova(user_client):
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
def test_settings_tabs(user_client, tab, marker):
    html = user_client.get("/settings", query_string={"tab": tab}).get_data(
        as_text=True
    )

    assert marker in html


def plugin_menu_groups(html):
    groups = {}
    for group in re.findall(r"<details.*?</details>", html, re.S):
        label, count = re.search(
            r'<summary>(.*?) <span class="section-group-count">(\d+)</span>', group
        ).groups()
        groups[label] = re.findall(r'hx-get="/fragments/settings/plugin/([^"]+)"', group)
        assert int(count) == len(groups[label])
    return groups


def test_plugins_tab_groups_the_sections_by_type(user_client, pyload_core):
    html = user_client.get("/settings?tab=plugins").get_data(as_text=True)
    groups = plugin_menu_groups(html)
    listed = [name for names in groups.values() for name in names]

    assert list(groups) == [
        "Addons",
        "Downloaders",
        "Decrypters",
        "Containers",
        "Accounts",
        "Captcha services",
        "Extractors",
    ]
    assert sorted(listed) == sorted(pyload_core.api.get_plugin_config_dict())
    assert "MediaLibrary" in groups["Addons"]
    assert "MegaCoNz" in groups["Downloaders"]
    assert "MegaCoNzFolder" in groups["Decrypters"]
    assert all(names == sorted(names) for names in groups.values())


def test_plugins_tab_opens_the_addons_only(user_client):
    html = user_client.get("/settings?tab=plugins").get_data(as_text=True)

    opened = re.findall(r"<details[^>]*\bopen\b[^>]*>\s*<summary>(\w+)", html)

    assert opened == ["Addons"]


def test_section_of_two_plugin_types_is_listed_with_the_first(user_client, pyload_core):
    plugins = pyload_core.plugin_manager.plugins
    addon_and_downloader = set(plugins["addon"]) & set(plugins["downloader"])
    downloader_and_account = set(plugins["downloader"]) & set(plugins["account"])

    html = user_client.get("/settings?tab=plugins").get_data(as_text=True)
    groups = plugin_menu_groups(html)

    assert addon_and_downloader and downloader_and_account
    assert addon_and_downloader <= set(groups["Addons"])
    assert not addon_and_downloader & set(groups["Downloaders"])
    assert downloader_and_account <= set(groups["Downloaders"])
    assert not downloader_and_account & set(groups["Accounts"])
    assert groups["Accounts"]


def test_section_without_a_plugin_is_listed_as_other(
    user_client, pyload_core, monkeypatch
):
    sections = pyload_core.api.get_plugin_config()
    leftover = SimpleNamespace(description="")
    monkeypatch.setattr(
        pyload_core.api, "get_plugin_config", lambda: {**sections, "NovaLeftover": leftover}
    )

    html = user_client.get("/settings?tab=plugins").get_data(as_text=True)
    groups = plugin_menu_groups(html)

    assert list(groups)[-1] == "Other"
    assert groups["Other"] == ["NovaLeftover"]


def test_config_section_renders_controls_by_type(user_client):
    download = user_client.get("/fragments/settings/core/download").get_data(
        as_text=True
    )
    general = user_client.get("/fragments/settings/core/general").get_data(as_text=True)
    proxy = user_client.get("/fragments/settings/core/proxy").get_data(as_text=True)

    assert download.lstrip().startswith('<form id="config-form"')
    assert 'hx-post="/fragments/settings/core/download"' in download
    assert re.search(r'type="number" id="option-max_downloads"', download)
    assert re.search(r'type="checkbox" id="option-limit_speed"', download)
    assert (
        'data-browse-for="folder" data-browse-input="option-storage_folder"' in general
    )
    assert "<option selected>http</option>" in proxy
    assert 'id="option-theme"' not in user_client.get(
        "/fragments/settings/core/webui"
    ).get_data(as_text=True)
    assert "<html" not in download


def test_plugin_config_section(user_client, pyload_core):
    plugin = sorted(pyload_core.api.get_plugin_config_dict())[0]

    response = user_client.get(f"/fragments/settings/plugin/{plugin}")

    assert response.status_code == 200
    assert f'hx-post="/fragments/settings/plugin/{plugin}"' in response.get_data(
        as_text=True
    )


ARCHIVE_PASSWORDS = "/fragments/settings/archive-passwords"


@pytest.fixture
def password_file(pyload_core, tmp_path):
    stored = pyload_core.config.get_plugin("ExtractArchive", "passwordfile")
    pyload_core.config.set_plugin(
        "ExtractArchive", "passwordfile", str(tmp_path / "passwords.txt")
    )
    yield tmp_path / "passwords.txt"
    pyload_core.config.set_plugin("ExtractArchive", "passwordfile", stored)


def _listed_passwords(html):
    field = re.search(r'<textarea id="archive-passwords-list"[^>]*>\n(.*?)</textarea>', html, re.S)
    return field and unescape(field[1])


def test_extract_archive_section_lists_the_archive_passwords(user_client, password_file):
    password_file.write_text("zorblax\n<quux> &\n", encoding="utf-8-sig")

    section = user_client.get("/fragments/settings/plugin/ExtractArchive")
    other_section = user_client.get("/fragments/settings/plugin/MediaLibrary")
    html = section.get_data(as_text=True)

    assert _listed_passwords(html) == "zorblax\n<quux> &\n"
    assert 'id="archive-passwords"' not in other_section.get_data(as_text=True)


def test_saved_archive_passwords_are_the_ones_the_addon_tries(user_client, password_file):
    from pyload.plugins.addons.ExtractArchive import ExtractArchive

    addon = SimpleNamespace(config={"passwordfile": str(password_file)}, passwords=[])

    response = user_client.post(
        ARCHIVE_PASSWORDS,
        data={"passwords": "zorblax\r\n\r\n quux \r\nzorblax\r\nfnord"},
    )
    ExtractArchive.reload_passwords(addon)

    assert _events(response)["showToast"]["message"] == "Passwords saved"
    assert _listed_passwords(response.get_data(as_text=True)) == "zorblax\n quux \nfnord\n"
    assert addon.passwords == ["zorblax", " quux ", "fnord"]


def test_archive_passwords_are_empty_until_a_file_exists(user_client, password_file):
    html = user_client.get("/fragments/settings/plugin/ExtractArchive").get_data(
        as_text=True
    )

    assert _listed_passwords(html) == ""
    assert 'class="notice notice-error"' not in html


def test_archive_password_file_that_cannot_be_used_says_why_and_keeps_what_was_typed(
    user_client, password_file
):
    password_file.mkdir()

    shown = user_client.get("/fragments/settings/plugin/ExtractArchive")
    saved = user_client.post(ARCHIVE_PASSWORDS, data={"passwords": "zorblax\r\nquux"})

    listed = []
    for response in (shown, saved):
        html = response.get_data(as_text=True)
        assert re.search(r'<p class="notice notice-error" role="alert">[^<]*passwords.txt', html)
        listed.append(_listed_passwords(html))
    assert listed == [None, "zorblax\nquux\n"]
    assert "HX-Trigger" not in saved.headers


def test_user_who_is_no_admin_edits_only_the_password_file_the_addon_starts_with(
    settings_only_client, pyload_core, password_file
):
    section = "/fragments/settings/plugin/ExtractArchive"
    password_file.write_text("zorblax\n")

    shown = settings_only_client.get(section)
    saved = settings_only_client.post(ARCHIVE_PASSWORDS, data={"passwords": "quux"})
    pyload_core.config.set_plugin("ExtractArchive", "passwordfile", "passwords.txt")
    started_with = settings_only_client.get(section)

    for response in (shown, saved):
        html = response.get_data(as_text=True)
        assert "zorblax" not in html
        assert 'class="notice notice-error"' in html
        assert _listed_passwords(html) is None
    assert password_file.read_text() == "zorblax\n"
    assert "HX-Trigger" not in saved.headers
    assert _listed_passwords(started_with.get_data(as_text=True)) == ""


def test_archive_passwords_need_the_settings_permission(list_only_client, password_file):
    response = list_only_client.post(ARCHIVE_PASSWORDS, data={"passwords": "zorblax"})

    assert response.status_code == 403
    assert not password_file.exists()


def _remembered_links(html):
    count = re.search(r'<p id="loaded-links-count">(\d+) ', html)
    return count and int(count[1])


def test_download_section_counts_the_loaded_links_and_forgets_them(
    user_client, pyload_core
):
    link = ("http://localhost/settings/loaded-before.bin", "DefaultPlugin")
    key = pyload_core.plugin_manager.link_key(*link)
    pyload_core.db.add_finished_link(key, "Zorblax Station", 0)
    remembered = pyload_core.db.count_finished_links()

    section = user_client.get("/fragments/settings/core/download")
    other_section = user_client.get("/fragments/settings/core/general")
    known_before = key in pyload_core.files.known_links([link])
    forgotten = user_client.post("/fragments/settings/loaded-links/forget")

    assert _remembered_links(section.get_data(as_text=True)) == remembered
    assert 'id="loaded-links"' not in other_section.get_data(as_text=True)
    assert _events(forgotten)["showToast"]["message"] == "Loaded links forgotten"
    assert _remembered_links(forgotten.get_data(as_text=True)) == 0
    assert (known_before, key in pyload_core.files.known_links([link])) == (True, False)


@pytest.mark.parametrize(
    "path",
    ["/fragments/settings/core/nonsense", "/fragments/settings/elsewhere/download"],
)
def test_unknown_config_section_is_not_found(user_client, path):
    assert user_client.get(path).status_code == 404
    assert user_client.post(path).status_code == 404


def test_save_config_section(user_client, pyload_core, restore_download_config):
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
    user_client, pyload_core, restore_download_config
):
    before = pyload_core.config.get("download", "max_downloads")
    data = _form_values(pyload_core, "download", max_downloads="many")

    response = user_client.post("/fragments/settings/core/download", data=data)
    html = response.get_data(as_text=True)

    assert pyload_core.config.get("download", "max_downloads") == before
    assert "HX-Trigger" not in response.headers
    assert 'class="notice notice-error"' in html
    assert re.search(rf'id="option-max_downloads"[^>]*value="{before}"', html)


def test_resubmitting_the_stored_value_in_another_spelling_is_not_rejected(
    user_client, pyload_core, restore_download_config
):
    pyload_core.config.set("download", "max_downloads", 3)
    data = _form_values(pyload_core, "download", max_downloads="03")

    response = user_client.post("/fragments/settings/core/download", data=data)
    html = response.get_data(as_text=True)

    assert pyload_core.config.get("download", "max_downloads") == 3
    assert _events(response)["showToast"]["level"] == "info"
    assert 'class="notice notice-error"' not in html


def test_save_choice_option(user_client, pyload_core, restore_proxy_type):
    data = _form_values(pyload_core, "proxy", type="socks5")

    response = user_client.post("/fragments/settings/core/proxy", data=data)

    assert pyload_core.config.get("proxy", "type") == "socks5"
    assert "<option selected>socks5</option>" in response.get_data(as_text=True)


INJECTED_CONFIG_LINES = (
    '\ngeneral - "General":\n\tfolder storage_folder : "Injected" = /tmp/evil\n'
)


@pytest.mark.parametrize(
    "section, option, accepted_value",
    [("proxy", "type", "socks5"), ("permission", "user", "somebody")],
)
def test_newlines_cannot_inject_config_lines(
    settings_only_client, pyload_core, section, option, accepted_value
):
    config = pyload_core.config
    before = config.get(section, option)
    storage_folder = config.get("general", "storage_folder")
    data = _form_values(
        pyload_core, section, **{option: accepted_value + INJECTED_CONFIG_LINES}
    )

    response = settings_only_client.post(
        f"/fragments/settings/core/{section}", data=data
    )

    assert 'class="notice notice-error"' in response.get_data(as_text=True)
    assert config.get(section, option) == before
    assert config.get("general", "storage_folder") == storage_folder
    with open(config.configpath, encoding="utf-8") as config_file:
        assert "/tmp/evil" not in config_file.read()


def test_path_chooser_lists_folders(user_client, tmp_path):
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


def test_path_chooser_offers_files(user_client, tmp_path):
    (tmp_path / "cert.pem").write_text("x")

    html = user_client.get(
        "/fragments/paths", query_string={"kind": "file", "path": str(tmp_path)}
    ).get_data(as_text=True)

    assert f'data-choose-path="{tmp_path / "cert.pem"}"' in html
    assert f'data-choose-path="{tmp_path}"' not in html


def test_path_chooser_starts_at_nearest_existing_folder(user_client, tmp_path):
    (tmp_path / "cert.pem").write_text("x")

    for start in (tmp_path / "missing" / "deeper", tmp_path / "cert.pem"):
        html = user_client.get(
            "/fragments/paths", query_string={"kind": "folder", "path": str(start)}
        ).get_data(as_text=True)
        assert f'data-choose-path="{tmp_path}"' in html

    html = user_client.get("/fragments/paths?kind=folder").get_data(as_text=True)
    assert re.search(r'data-choose-path="/[^"]*"', html)
    assert user_client.get("/fragments/paths?kind=socket").status_code == 400


def test_path_chooser_skips_names_that_are_not_valid_unicode(user_client, tmp_path):
    (tmp_path / "Movies").mkdir()
    os.mkdir(os.fsencode(tmp_path) + b"/broken \xff name")

    response = user_client.get(
        "/fragments/paths", query_string={"kind": "folder", "path": str(tmp_path)}
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert ">Movies</button>" in html
    assert "broken" not in html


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


def test_accounts_list(user_client, pyload_core, monkeypatch):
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


def test_accounts_empty_state(user_client, pyload_core, monkeypatch):
    monkeypatch.setattr(pyload_core.api, "get_accounts", lambda refresh: [])

    html = user_client.get("/fragments/accounts").get_data(as_text=True)

    assert 'class="empty"' in html
    assert 'id="account-add"' in html


def test_add_account(user_client, pyload_core, monkeypatch):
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


def _update_accounts(client, rows):
    columns = ("type", "login", "password", "time", "limit_dl")
    data = {column: [row[column] for row in rows] for column in columns}
    return client.post("/fragments/accounts/update", data=data)


MEGA_ROW = {
    "type": "MegaCoNz",
    "login": "me@example.org",
    "password": "",
    "time": "0:00-6:00",
    "limit_dl": "3",
}
ALLDEBRID_ROW = {
    "type": "AlldebridCom",
    "login": 'odd "name"',
    "password": "",
    "time": "",
    "limit_dl": "0",
}


def test_saving_untouched_accounts_updates_none(user_client, pyload_core, monkeypatch):
    _fake_accounts(monkeypatch, pyload_core)
    calls = _record_calls(monkeypatch, pyload_core.api, "update_account")

    response = _update_accounts(user_client, [MEGA_ROW, ALLDEBRID_ROW])

    assert response.status_code == 200
    assert calls == []
    assert "showToast" in _events(response)


@pytest.mark.parametrize(
    "row, changes, expected_call",
    [
        (
            MEGA_ROW,
            {"time": " 1:00-2:00 ", "limit_dl": "4"},
            (
                "MegaCoNz",
                "me@example.org",
                None,
                {"time": ["1:00-2:00"], "limit_dl": ["4"]},
            ),
        ),
        (MEGA_ROW, {"time": ""}, ("MegaCoNz", "me@example.org", None, {"time": []})),
        (
            MEGA_ROW,
            {"limit_dl": "0"},
            ("MegaCoNz", "me@example.org", None, {"limit_dl": ["0"]}),
        ),
        (
            ALLDEBRID_ROW,
            {"password": "new secret"},
            ("AlldebridCom", 'odd "name"', "new secret", {}),
        ),
        (MEGA_ROW, {"time": "nonsense", "limit_dl": "x"}, None),
        (ALLDEBRID_ROW, {"login": "deleted meanwhile", "password": "secret"}, None),
    ],
)
def test_update_accounts_sends_only_what_changed(
    user_client, pyload_core, monkeypatch, row, changes, expected_call
):
    _fake_accounts(monkeypatch, pyload_core)
    calls = _record_calls(monkeypatch, pyload_core.api, "update_account")

    untouched = ALLDEBRID_ROW if row is MEGA_ROW else MEGA_ROW
    response = _update_accounts(user_client, [untouched, {**row, **changes}])

    assert response.status_code == 200
    assert calls == ([expected_call] if expected_call else [])


def test_update_accounts_rejects_uneven_columns(user_client):
    response = user_client.post(
        "/fragments/accounts/update", data={"type": ["A", "B"], "login": ["only one"]}
    )
    assert response.status_code == 400


def test_delete_account(user_client, pyload_core, monkeypatch):
    _fake_accounts(monkeypatch, pyload_core)
    calls = _record_calls(monkeypatch, pyload_core.api, "remove_account")

    response = user_client.post(
        "/fragments/accounts/delete",
        data={"delete_type": "MegaCoNz", "delete_login": "me@example.org"},
    )

    assert response.status_code == 200
    assert calls == [("MegaCoNz", "me@example.org")]


def test_users_list(user_client, temporary_user):
    html = user_client.get("/fragments/users").get_data(as_text=True)

    assert f'id="user-{temporary_user.id}"' in html
    assert f'id="user-delete-{temporary_user.id}"' in html
    assert "nova_temporary" in html
    own_card = html[html.index(">pyload</h2>") :].split("</form>")[0]
    assert 'name="admin" checked disabled' in own_card
    assert "user-delete-" not in own_card
    assert 'name="perms" value="SETTINGS"' in html


def test_add_user(app, user_client, pyload_core):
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


def test_set_user_permissions(user_client, pyload_core, temporary_user):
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


def test_admin_cannot_demote_or_delete_themself(user_client, pyload_core):
    own = _user_named(pyload_core, "pyload")

    response = user_client.post(f"/fragments/users/{own.id}/permissions", data={})
    assert response.status_code == 200
    assert _user_named(pyload_core, "pyload").role == 0

    assert user_client.post(f"/fragments/users/{own.id}/delete").status_code == 403
    assert _user_named(pyload_core, "pyload") is not None
    assert user_client.get("/fragments/users").status_code == 200


def test_delete_user(user_client, pyload_core, temporary_user):
    response = user_client.post(f"/fragments/users/{temporary_user.id}/delete")

    assert response.status_code == 200
    assert _user_named(pyload_core, temporary_user.name) is None
    assert "nova_temporary" not in response.get_data(as_text=True)
    assert user_client.post("/fragments/users/987654/delete").status_code == 404


def test_change_password(user_client, pyload_core, temporary_user):
    path = f"/fragments/users/{temporary_user.id}/password"
    api = pyload_core.api

    response = user_client.get(path)
    assert f'hx-post="{path}"' in response.get_data(as_text=True)
    assert "nova_temporary" in response.get_data(as_text=True)

    assert 'name="current_password"' not in response.get_data(as_text=True)

    for new, repeat in [("new", "different"), ("", "")]:
        response = user_client.post(
            path, data={"new_password": new, "new_password_repeat": repeat}
        )
        assert 'class="notice notice-error"' in response.get_data(as_text=True)
        assert "HX-Trigger" not in response.headers
    assert api.check_auth(temporary_user.name, "first password")

    response = user_client.post(
        path,
        data={"new_password": "second password", "new_password_repeat": "second password"},
    )
    assert _events(response)["closeDialog"] == {"id": "settings-dialog"}
    assert api.check_auth(temporary_user.name, "second password")
    assert not api.check_auth(temporary_user.name, "first password")
    stored = _user_named(pyload_core, temporary_user.name)
    assert (stored.role, stored.permission) == (temporary_user.role, temporary_user.permission)


@pytest.fixture
def own_account(pyload_core, list_only_client):
    return SimpleNamespace(
        client=list_only_client,
        password="nova_list_only_password",
        user=_user_named(pyload_core, "nova_list_only"),
    )


def test_user_changes_the_own_password_with_the_current_one(pyload_core, own_account):
    path = f"/fragments/users/{own_account.user.id}/password"
    api = pyload_core.api

    assert 'name="current_password"' in own_account.client.get(path).get_data(as_text=True)

    response = own_account.client.post(
        path,
        data={
            "current_password": "wrong password",
            "new_password": "second password",
            "new_password_repeat": "second password",
        },
    )
    assert 'class="notice notice-error"' in response.get_data(as_text=True)
    assert api.check_auth(own_account.user.name, own_account.password)

    response = own_account.client.post(
        path,
        data={
            "current_password": own_account.password,
            "new_password": "second password",
            "new_password_repeat": "second password",
        },
    )
    assert _events(response)["closeDialog"] == {"id": "settings-dialog"}
    assert api.check_auth(own_account.user.name, "second password")


def test_user_manages_the_own_api_keys(pyload_core, own_account):
    path = f"/fragments/users/{own_account.user.id}/apikeys"
    api = pyload_core.api

    assert own_account.client.get(path).status_code == 200

    response = own_account.client.post(
        path, data={"name": "own key", "password": own_account.password}
    )
    (stored,) = api.get_apikeys(own_account.user.name)["data"]
    assert stored["name"] == "own key"
    assert 'id="new-apikey"' in response.get_data(as_text=True)

    response = own_account.client.post(f"{path}/{stored['id']}/delete")
    assert response.status_code == 200
    assert api.get_apikeys(own_account.user.name)["data"] == []


def test_user_does_not_reach_the_account_of_another_user(
    pyload_core, own_account, temporary_user
):
    other = f"/fragments/users/{temporary_user.id}"
    passwords = {"new_password": "taken over", "new_password_repeat": "taken over"}

    assert own_account.client.get(f"{other}/password").status_code == 403
    assert own_account.client.post(f"{other}/password", data=passwords).status_code == 403
    assert own_account.client.get(f"{other}/apikeys").status_code == 403
    assert own_account.client.post(f"{other}/apikeys").status_code == 403
    assert own_account.client.post(f"{other}/apikeys/1/delete").status_code == 403
    assert pyload_core.api.check_auth(temporary_user.name, "first password")


def test_account_page_offers_the_own_password_and_api_keys(own_account):
    html = own_account.client.get("/account").get_data(as_text=True)

    assert f'hx-get="/fragments/users/{own_account.user.id}/password"' in html
    assert f'hx-get="/fragments/users/{own_account.user.id}/apikeys"' in html
    assert 'id="settings-dialog" class="dialog" aria-labelledby="settings-dialog-title"' in html
    assert 'href="/account" aria-current="page"' in html


def test_account_page_sends_anonymous_users_to_login(anonymous_client):
    response = anonymous_client.get("/account")

    assert response.status_code == 302
    assert response.headers["Location"] == "/login?next=account"


def test_api_keys(user_client, pyload_core, temporary_user):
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
    assert not api.check_apikey(key)["success"]
    assert "apikey-delete-" not in response.get_data(as_text=True)


def test_api_key_times_carry_the_moment_for_the_browser_time_zone(
    user_client, pyload_core, temporary_user
):
    from datetime import datetime, timezone

    path = f"/fragments/users/{temporary_user.id}/apikeys"
    expires = 4102444800000
    pyload_core.api.generate_apikey(
        temporary_user.name, "first password", "phone", expires
    )

    html = user_client.get(path).get_data(as_text=True)

    moments = [
        datetime.fromisoformat(iso)
        for iso in re.findall(r'<time datetime="([^"]+)" data-local-time>', html)
    ]
    assert datetime.fromtimestamp(expires / 1000, tz=timezone.utc) in moments
    assert all(moment.tzinfo is not None for moment in moments)
    assert "<td>Never</td>" in html


def test_api_key_with_unrepresentable_expiry_is_rejected(
    user_client, pyload_core, temporary_user
):
    path = f"/fragments/users/{temporary_user.id}/apikeys"

    response = user_client.post(
        path,
        data={"name": "phone", "password": "first password", "expires": 10**17},
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'class="notice notice-error"' in html
    assert 'value="phone"' in html
    assert pyload_core.api.get_apikeys(temporary_user.name)["data"] == []


def test_api_key_stored_with_unrepresentable_expiry_can_be_listed_and_deleted(
    user_client, pyload_core, temporary_user
):
    path = f"/fragments/users/{temporary_user.id}/apikeys"
    api = pyload_core.api
    api.generate_apikey(temporary_user.name, "first password", "broken", 10**17)
    (stored,) = api.get_apikeys(temporary_user.name)["data"]

    response = user_client.get(path)
    assert response.status_code == 200
    assert f'id="apikey-delete-{stored["id"]}"' in response.get_data(as_text=True)

    assert user_client.post(f"{path}/{stored['id']}/delete").status_code == 200
    assert api.get_apikeys(temporary_user.name)["data"] == []


@pytest.mark.parametrize(
    "action, method_name", [("restart", "restart"), ("quit", "kill")]
)
def test_restart_and_quit_call_the_api(
    user_client, pyload_core, monkeypatch, action, method_name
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
    ("post", "/fragments/settings/loaded-links/forget"),
    ("get", "/fragments/paths?kind=folder"),
]


@pytest.mark.parametrize(
    "method, path", ADMIN_ONLY_REQUESTS + ACCOUNT_REQUESTS + SETTINGS_REQUESTS
)
def test_settings_fragments_send_anonymous_users_to_login(
    anonymous_client, method, path
):
    response = getattr(anonymous_client, method)(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_settings_permission_does_not_reach_users_or_accounts(
    settings_only_client, pyload_core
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


def test_list_permission_does_not_reach_settings(list_only_client):
    for method, path in SETTINGS_REQUESTS + ADMIN_ONLY_REQUESTS:
        response = getattr(list_only_client, method)(path)
        assert response.status_code == 403, path


@pytest.mark.parametrize(
    "path",
    [
        "/fragments/accounts/new",
        "/fragments/users/new",
        "/fragments/users/{user_id}/password",
        "/fragments/users/{user_id}/apikeys",
    ],
)
def test_settings_dialog_content_names_the_dialog(user_client, pyload_core, path):
    user_id = next(iter(pyload_core.api.get_all_userdata()))

    settings_html = user_client.get("/settings?tab=users").get_data(as_text=True)
    fragment_html = user_client.get(path.format(user_id=user_id)).get_data(as_text=True)

    assert (
        'id="settings-dialog" class="dialog" aria-labelledby="settings-dialog-title"'
        in settings_html
    )
    assert '<h2 id="settings-dialog-title">' in fragment_html


def test_path_chooser_names_its_dialog_and_parent_entry(user_client, tmp_path):
    html = user_client.get(
        "/fragments/paths", query_string={"kind": "file", "path": str(tmp_path)}
    )
    html = html.get_data(as_text=True)

    assert '<h2 id="path-chooser-title">' in html
    assert 'aria-label="Parent folder">..</button>' in html
    assert re.search(r"data-close-dialog\s+autofocus", html)
