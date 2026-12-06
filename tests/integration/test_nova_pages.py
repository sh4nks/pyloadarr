import re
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


@pytest.mark.parametrize("jump_time", ["2026-12-06T10:00:40", "2026-12-06 10:00:40"])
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


def test_files_page_lists_folders_and_files(user_client, storage_folder):
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "first.bin").write_bytes(b"first")
    (storage_folder / "package" / "second.bin").write_bytes(b"second")
    (storage_folder / "empty").mkdir()
    (storage_folder / "loose.txt").write_text("loose")

    response = user_client.get("/files")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert "bootstrap" not in html.lower()
    assert html.count('<details class="folder">') == 2
    assert '<span class="folder-name">package</span>' in html
    assert '<span class="badge">2</span>' in html
    assert 'href="/files/get/package/first.bin" download>first.bin</a>' in html
    assert 'href="/files/get/package/second.bin" download>second.bin</a>' in html
    assert 'href="/files/get/loose.txt" download>loose.txt</a>' in html
    assert "No files in this folder" in html


def test_files_page_links_download_the_file(user_client, storage_folder):
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "with space & more.bin").write_bytes(b"content")

    html = user_client.get("/files").get_data(as_text=True)
    link = re.search(r'href="(/files/get/package/[^"]+)" download>([^<]+)<', html)

    assert link.group(2) == "with space &amp; more.bin"
    response = user_client.get(unescape(link.group(1)))
    assert response.status_code == 200
    assert response.data == b"content"
    assert "attachment" in response.headers["Content-Disposition"]


def test_files_page_without_files_shows_empty_state(user_client, storage_folder):
    html = user_client.get("/files").get_data(as_text=True)

    assert 'class="empty"' in html
    assert "file-browser" not in html


def test_files_page_reports_a_missing_download_folder(user_client, storage_folder):
    storage_folder.rmdir()

    html = user_client.get("/files").get_data(as_text=True)

    assert '<p class="notice">Download directory not found.</p>' in html


def test_files_page_requires_download_permission(list_only_client):
    assert list_only_client.get("/files").status_code == 403


def test_info_page_shows_installation_facts(user_client, pyload_core):
    response = user_client.get("/info")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert "bootstrap" not in html.lower()
    assert f"<dd>{pyload_core.api.get_server_version()}</dd>" in html
    assert f"<dd>{pyload_core.api.get_userdir()}</dd>" in html
    assert f"<dd>{pyload_core.config.get('general', 'storage_folder')}</dd>" in html
    assert 'href="https://github.com/pyload/pyload/issues"' in html
    assert "twitter" not in html.lower()


def test_info_page_requires_status_permission(list_only_client):
    assert list_only_client.get("/info").status_code == 403
