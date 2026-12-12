import json
import logging
import os
import re
from datetime import datetime
from html import unescape

import pytest

LOG_LINE_COUNT = 50
DEFAULT_LINES_PER_PAGE = 34


def _log_line(number, level="INFO", message=None):
    message = message or f"message {number}"
    return f"[2026-12-06 10:00:{number - 1:02d}]  {level}          pyload  {message}\n"


def _shown_line_numbers(response):
    html = response.get_data(as_text=True)
    return [int(number) for number in re.findall(r'class="log-number">(\d+)<', html)]


@pytest.fixture
def log_lines(pyload_core, monkeypatch):
    lines = [_log_line(number) for number in range(1, LOG_LINE_COUNT + 1)]
    monkeypatch.setattr(pyload_core.api, "get_log", lambda offset=0: lines)
    return lines


@pytest.fixture
def default_log_options(user_client):
    yield
    user_client.post("/logs", data={"perpage": DEFAULT_LINES_PER_PAGE})


@pytest.fixture
def storage_folder(pyload_core, tmp_path):
    original = pyload_core.config.get("general", "storage_folder")
    pyload_core.config.set("general", "storage_folder", str(tmp_path))
    yield tmp_path
    pyload_core.config.set("general", "storage_folder", original)


def test_logs_page_is_rendered_by_nova(user_client, log_lines):
    response = user_client.get("/logs")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert "bootstrap" not in html.lower()
    assert 'id="log-view"' in html
    assert '<a href="/logs" aria-current="page">' in html


def test_logs_page_shows_the_newest_lines_by_default(user_client, log_lines):
    response = user_client.get("/logs")
    html = response.get_data(as_text=True)

    first_shown = LOG_LINE_COUNT - DEFAULT_LINES_PER_PAGE + 1
    assert _shown_line_numbers(response) == list(range(first_shown, LOG_LINE_COUNT + 1))
    assert f"message {LOG_LINE_COUNT}" in html
    assert "2026-12-06 10:00:49" in html
    assert 'data-level="INFO"' in html
    assert 'hx-post="/logs"' in html


def test_logs_page_starts_at_the_requested_line(user_client, log_lines):
    response = user_client.get("/logs/1")
    html = response.get_data(as_text=True)

    assert _shown_line_numbers(response) == list(range(1, DEFAULT_LINES_PER_PAGE + 1))
    assert 'href="/logs/1" rel="prev"' in html
    assert f'href="/logs/{DEFAULT_LINES_PER_PAGE + 1}" rel="next"' in html
    assert 'id="log-options" class="toolbar-end log-options" hx-post="/logs/1"' in html


def test_logs_page_marks_lines_without_a_log_header_as_continuation(
    user_client, pyload_core, monkeypatch
):
    lines = [
        _log_line(1, level="ERROR", message="download failed"),
        "Traceback (most recent call last):\n",
        '  File "<stdin>", line 1, in <module>\n',
    ]
    monkeypatch.setattr(pyload_core.api, "get_log", lambda offset=0: lines)

    html = user_client.get("/logs").get_data(as_text=True)

    assert 'data-level="ERROR"' in html
    assert html.count("log-continuation") == 2
    assert "File &#34;&lt;stdin&gt;&#34;, line 1" in html
    assert "<stdin>" not in html


def test_logs_options_change_page_size_and_order(
    user_client, log_lines, default_log_options
):
    response = user_client.post("/logs", data={"perpage": "20", "reversed": "on"})
    html = response.get_data(as_text=True)

    assert _shown_line_numbers(response) == list(
        range(LOG_LINE_COUNT, LOG_LINE_COUNT - 20, -1)
    )
    assert '<option value="20" selected>' in html
    assert re.search(r'name="reversed"\s+checked', html)
    assert _shown_line_numbers(user_client.get("/logs")) == list(
        range(LOG_LINE_COUNT, LOG_LINE_COUNT - 20, -1)
    )


def test_logs_page_can_show_all_lines(user_client, log_lines, default_log_options):
    response = user_client.post("/logs", data={"perpage": "0"})
    html = response.get_data(as_text=True)

    assert _shown_line_numbers(response) == list(range(1, LOG_LINE_COUNT + 1))
    assert 'rel="prev"' not in html
    assert 'rel="next"' not in html


def test_logs_page_ignores_a_page_size_that_is_not_offered(
    user_client, log_lines, default_log_options
):
    response = user_client.post("/logs", data={"perpage": "-5"})

    first_shown = LOG_LINE_COUNT - DEFAULT_LINES_PER_PAGE + 1
    assert _shown_line_numbers(response) == list(range(first_shown, LOG_LINE_COUNT + 1))


@pytest.mark.parametrize(
    "jump_time",
    [
        "2026-12-06T10:00:40",
        "2026-12-06 10:00:40",
        datetime(2026, 12, 6, 10, 0, 40).astimezone().isoformat(),
    ],
    ids=["T separator", "space separator", "with UTC offset"],
)
def test_logs_jump_to_time_starts_at_the_first_line_from_then(
    user_client, log_lines, default_log_options, jump_time
):
    response = user_client.post(
        "/logs", data={"from": jump_time, "perpage": str(DEFAULT_LINES_PER_PAGE)}
    )
    html = response.get_data(as_text=True)

    assert _shown_line_numbers(response) == list(range(41, LOG_LINE_COUNT + 1))
    assert 'value="2026-12-06T10:00:40"' in html
    assert 'class="toolbar-end log-options" hx-post="/logs/41"' in html


def test_logs_page_past_the_last_line_shows_the_newest_lines(user_client, log_lines):
    response = user_client.get("/logs/999999")

    newest_page_start = LOG_LINE_COUNT - DEFAULT_LINES_PER_PAGE + 1
    assert _shown_line_numbers(response) == list(
        range(newest_page_start, LOG_LINE_COUNT + 1)
    )


def test_logs_jump_past_the_last_line_keeps_the_pager_usable(
    user_client, pyload_core, monkeypatch, default_log_options
):
    lines = [_log_line(number) for number in range(1, 11)]
    monkeypatch.setattr(pyload_core.api, "get_log", lambda offset=0: lines)

    response = user_client.post(
        "/logs",
        data={"from": "2030-01-01T00:00:00", "perpage": str(DEFAULT_LINES_PER_PAGE)},
    )
    html = response.get_data(as_text=True)

    assert _shown_line_numbers(response) == []
    assert "/logs/-" not in html
    for link in re.findall(r'href="(/logs/\d+)" rel="(?:prev|next)"', html):
        assert _shown_line_numbers(user_client.get(link)) == list(range(1, 11))


def test_logs_jump_keeps_page_size_and_order(
    user_client, log_lines, default_log_options
):
    user_client.post("/logs", data={"perpage": "20", "reversed": "on"})

    html = user_client.get("/logs").get_data(as_text=True)

    jump_form = html[html.index('id="log-jump"') :]
    assert '<input type="hidden" name="perpage" value="20">' in jump_form
    assert '<input type="hidden" name="reversed" value="on">' in jump_form


def test_logs_page_without_entries_shows_empty_state(
    user_client, pyload_core, monkeypatch
):
    monkeypatch.setattr(pyload_core.api, "get_log", lambda offset=0: [])

    html = user_client.get("/logs").get_data(as_text=True)

    assert 'class="empty"' in html
    assert 'class="card log"' not in html


def test_logs_page_warns_when_file_log_is_disabled(
    user_client, pyload_core, monkeypatch, log_lines
):
    get_config_value = pyload_core.api.get_config_value

    def without_file_log(section, option, *args, **kwargs):
        if (section, option) == ("log", "filelog"):
            return False
        return get_config_value(section, option, *args, **kwargs)

    monkeypatch.setattr(pyload_core.api, "get_config_value", without_file_log)

    html = user_client.get("/logs").get_data(as_text=True)

    assert "File log is disabled" in html


def test_logs_page_requires_logs_permission(list_only_client, anonymous_client):
    assert list_only_client.get("/logs").status_code == 403

    response = anonymous_client.get("/logs")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def _file_rows(html):
    rows = re.findall(r'<tr id="entry-\d+">(.*?)</tr>', html, re.DOTALL)
    return [" ".join(re.sub(r"<[^>]+>", " ", row).split()) for row in rows]


def test_files_page_lists_folders_before_files(user_client, storage_folder):
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "first.bin").write_bytes(b"first")
    (storage_folder / "package" / "second.bin").write_bytes(b"second")
    (storage_folder / "Empty").mkdir()
    (storage_folder / "loose.txt").write_bytes(b"x" * 2048)
    os.utime(storage_folder / "loose.txt", (1_800_000_000, 1_800_000_000))

    response = user_client.get("/files")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    names_and_sizes = [row.split(" 20")[0] for row in _file_rows(html)]
    assert names_and_sizes[:2] == ["Empty 0 items", "package 2 items"]
    assert names_and_sizes[2] == "loose.txt 2.00 KiB"
    assert '<a class="folder" href="/files?path=package">package</a>' in html
    assert 'href="/files/get/loose.txt" download>loose.txt</a>' in html
    assert '<time datetime="2027-01-15T08:00:00+00:00" data-local-time>' in html
    assert "first.bin" not in html


def test_files_page_opens_folders_at_any_depth(user_client, storage_folder):
    (storage_folder / "package" / "season 1" / "extras").mkdir(parents=True)
    (storage_folder / "package" / "season 1" / "extras" / "deep & down.bin").write_bytes(b"deep")

    html = user_client.get("/files?path=package/season 1/extras").get_data(as_text=True)

    assert '<a href="/files">Download folder</a>' in html
    assert '<a href="/files?path=package">package</a>' in html
    assert '<a href="/files?path=package/season+1">season 1</a>' in html.replace("%20", "+").replace("%2F", "/")
    assert '<span aria-current="page">extras</span>' in html
    link = re.search(r'href="(/files/get/package/[^"]+)" download>([^<]+)<', html)
    assert link.group(2) == "deep &amp; down.bin"
    response = user_client.get(unescape(link.group(1)))
    assert response.status_code == 200
    assert response.data == b"deep"
    assert "attachment" in response.headers["Content-Disposition"]


def test_files_page_shows_an_empty_folder(user_client, storage_folder):
    (storage_folder / "package").mkdir()

    html = user_client.get("/files?path=package").get_data(as_text=True)

    assert "No files in this folder" in html
    assert "<table" not in html


def test_files_page_without_files_shows_empty_state(user_client, storage_folder):
    html = user_client.get("/files").get_data(as_text=True)

    assert 'class="empty"' in html
    assert "<table" not in html


@pytest.mark.parametrize(
    "path, status",
    [
        ("../", 403),
        ("package/../../", 403),
        ("/etc", 404),
        ("escape", 403),
        ("missing", 404),
        ("loose.txt", 404),
    ],
)
def test_files_page_stays_inside_the_download_folder(user_client, storage_folder, tmp_path_factory, path, status):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.txt").write_text("secret")
    (storage_folder / "escape").symlink_to(outside, target_is_directory=True)
    (storage_folder / "loose.txt").write_text("loose")

    response = user_client.get("/files", query_string={"path": path})

    assert response.status_code == status
    assert "secret.txt" not in response.get_data(as_text=True)


def test_files_page_lists_a_name_that_is_not_text_without_links(user_client, storage_folder):
    with open(os.path.join(os.fsencode(storage_folder), b"caf\xe9.bin"), "wb") as file:
        file.write(b"latin")

    response = user_client.get("/files")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<span>caf\ufffd.bin</span>" in html
    assert "/files/get/" not in html
    assert "delete-entry-" not in html


def test_files_page_counts_only_the_items_of_folders_it_can_open(
    user_client, storage_folder, tmp_path_factory
):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.txt").write_text("secret")
    (storage_folder / "escape").symlink_to(outside, target_is_directory=True)
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "first.bin").write_bytes(b"first")
    (storage_folder / "package" / "second.bin").write_bytes(b"second")

    html = user_client.get("/files").get_data(as_text=True)

    assert "2 items" in html
    assert "1 item" not in html


def test_files_page_reports_a_folder_it_is_not_allowed_to_read(user_client, storage_folder):
    (storage_folder / "locked").mkdir(mode=0)

    response = user_client.get("/files", query_string={"path": "locked"})

    assert response.status_code == 403
    assert "pyLoad is not allowed to read this folder." in response.get_data(as_text=True)


def test_files_page_reports_a_missing_download_folder(user_client, storage_folder):
    storage_folder.rmdir()

    html = user_client.get("/files").get_data(as_text=True)

    assert '<p class="notice">Download directory not found.</p>' in html


def test_status_of_a_paused_queue_without_a_download_folder(
    user_client, pyload_core, monkeypatch, storage_folder
):
    monkeypatch.setattr(pyload_core.thread_manager, "pause", True)
    storage_folder.rmdir()

    response = user_client.get("/fragments/status")

    assert response.status_code == 200
    assert 'id="server-resume"' in response.get_data(as_text=True)


def test_files_page_requires_download_permission(list_only_client):
    assert list_only_client.get("/files").status_code == 403


def test_delete_file(user_client, storage_folder):
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "first.bin").write_bytes(b"first")
    (storage_folder / "package" / "second.bin").write_bytes(b"second")
    html = user_client.get("/files?path=package").get_data(as_text=True)
    assert "hx-vals='{\"path\": \"package/first.bin\"}'" in html

    response = user_client.post("/fragments/files/delete", data={"path": "package/first.bin"})
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert not (storage_folder / "package" / "first.bin").exists()
    assert (storage_folder / "package" / "second.bin").exists()
    assert html.lstrip().startswith('<section id="files"')
    assert "first.bin" not in html
    assert "second.bin" in html
    assert '<span aria-current="page">package</span>' in html
    assert json.loads(response.headers["HX-Trigger"])["showToast"]["message"] == "Deleted"


def test_delete_folder_removes_what_is_in_it(user_client, storage_folder):
    (storage_folder / "package" / "sub").mkdir(parents=True)
    (storage_folder / "package" / "sub" / "deep.bin").write_bytes(b"deep")
    (storage_folder / "keep.txt").write_text("keep")

    response = user_client.post("/fragments/files/delete", data={"path": "package"})

    assert response.status_code == 200
    assert not (storage_folder / "package").exists()
    assert (storage_folder / "keep.txt").exists()
    assert "keep.txt" in response.get_data(as_text=True)


def test_delete_removes_a_link_and_keeps_what_it_points_to(user_client, storage_folder, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "kept.txt").write_text("kept")
    (storage_folder / "escape").symlink_to(outside, target_is_directory=True)

    response = user_client.post("/fragments/files/delete", data={"path": "escape"})

    assert response.status_code == 200
    assert not (storage_folder / "escape").is_symlink()
    assert (outside / "kept.txt").exists()


@pytest.mark.parametrize("path", ["", ".", "..", "../outside", "package/../..", "escape/kept.txt", "/etc/hostname"])
def test_delete_stays_inside_the_download_folder(user_client, storage_folder, tmp_path_factory, path):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "kept.txt").write_text("kept")
    (storage_folder / "escape").symlink_to(outside, target_is_directory=True)
    (storage_folder / "package").mkdir()

    response = user_client.post("/fragments/files/delete", data={"path": path})

    assert response.status_code in (403, 404)
    assert storage_folder.exists()
    assert (storage_folder / "package").exists()
    assert (outside / "kept.txt").exists()
    assert os.path.exists("/etc/hostname")


def test_delete_of_a_file_that_is_already_gone_refreshes_the_list(user_client, storage_folder):
    (storage_folder / "left.txt").write_text("left")

    response = user_client.post("/fragments/files/delete", data={"path": "gone.txt"})

    assert response.status_code == 200
    assert "left.txt" in response.get_data(as_text=True)


def test_delete_logs_the_path_on_one_line(user_client, storage_folder, caplog):
    (storage_folder / "first\nsecond").write_text("gone")

    with caplog.at_level(logging.INFO):
        user_client.post("/fragments/files/delete", data={"path": "first\nsecond"})

    (message,) = [
        record.getMessage() for record in caplog.records if "deleted" in record.getMessage()
    ]
    assert "'first\\nsecond'" in message
    assert "\n" not in message


def test_files_page_logs_a_refused_path_on_one_line(user_client, storage_folder, caplog):
    with caplog.at_level(logging.WARNING):
        user_client.get("/files", query_string={"path": "../first\nsecond"})

    (message,) = [
        record.getMessage() for record in caplog.records if "traversal" in record.getMessage()
    ]
    assert "\n" not in message


def test_delete_of_a_path_below_a_file_is_not_found(user_client, storage_folder):
    (storage_folder / "kept.txt").write_text("kept")

    response = user_client.post("/fragments/files/delete", data={"path": "kept.txt/inner"})

    assert response.status_code == 404
    assert (storage_folder / "kept.txt").exists()


def test_delete_reports_what_it_is_not_allowed_to_delete(user_client, storage_folder):
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "kept.bin").write_bytes(b"kept")
    (storage_folder / "package").chmod(0o500)

    response = user_client.post("/fragments/files/delete", data={"path": "package/kept.bin"})

    (storage_folder / "package").chmod(0o700)
    assert response.status_code == 200
    assert json.loads(response.headers["HX-Trigger"])["showToast"]["level"] == "error"
    assert "kept.bin" in response.get_data(as_text=True)


DELETE_PERMISSION = 2
DOWNLOAD_PERMISSION = 64
USER_ROLE = 1


@pytest.fixture
def client_with_permission(app, pyload_core):
    app.config.update({"WTF_CSRF_ENABLED": False})
    username, password = "nova_files_user", "nova_files_password"

    def sign_in(permission):
        with app.app_context():
            pyload_core.api.add_user(username, password)
            pyload_core.api.set_user_permission(username, permission, USER_ROLE)
        client = app.test_client()
        client.post("/login", data={"username": username, "password": password})
        return client

    yield sign_in
    with app.app_context():
        pyload_core.api.remove_user(username)


@pytest.mark.parametrize("permission", [DELETE_PERMISSION, DOWNLOAD_PERMISSION])
def test_delete_needs_the_delete_and_the_download_permission(client_with_permission, storage_folder, permission):
    (storage_folder / "kept.txt").write_text("kept")

    response = client_with_permission(permission).post("/fragments/files/delete", data={"path": "kept.txt"})

    assert response.status_code == 403
    assert (storage_folder / "kept.txt").exists()


def test_delete_works_with_both_permissions(client_with_permission, storage_folder):
    (storage_folder / "gone.txt").write_text("gone")
    client = client_with_permission(DELETE_PERMISSION | DOWNLOAD_PERMISSION)

    response = client.post("/fragments/files/delete", data={"path": "gone.txt"})

    assert response.status_code == 200
    assert not (storage_folder / "gone.txt").exists()


def test_files_page_hides_delete_without_the_permission(client_with_permission, storage_folder):
    (storage_folder / "kept.txt").write_text("kept")

    html = client_with_permission(DOWNLOAD_PERMISSION).get("/files").get_data(as_text=True)

    assert "kept.txt" in html
    assert "delete-entry-" not in html


def test_info_page_shows_installation_facts(user_client, pyload_core):
    response = user_client.get("/info")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert "bootstrap" not in html.lower()
    assert f"<dd>{pyload_core.api.get_server_version()}</dd>" in html
    assert f"<dd>{pyload_core.api.get_userdir()}</dd>" in html
    assert f"<dd>{pyload_core.config.get('general', 'storage_folder')}</dd>" in html
    assert 'href="https://github.com/sh4nks/pyloadarr"' in html
    assert 'href="https://github.com/sh4nks/pyloadarr/issues"' in html
    assert "twitter" not in html.lower()


def test_info_page_requires_status_permission(list_only_client):
    assert list_only_client.get("/info").status_code == 403
