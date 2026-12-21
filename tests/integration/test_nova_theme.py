import base64
import io
import itertools
import json
import os
import re
import time
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

USERNAME = "pyload"


def test_certificates_are_verified_by_default(tmp_path):
    from pyload.core.config.parser import ConfigParser

    assert ConfigParser(str(tmp_path / "fresh")).get("general", "ssl_verify") == "on"


@pytest.mark.parametrize(
    "stored, loaded",
    [
        ("True", "on"),
        ("False", "off"),
        ("on (using aia-chaser)", "on (using aia-chaser)"),
    ],
)
def test_ssl_verify_stored_as_boolean_is_loaded_as_choice(tmp_path, stored, loaded):
    from pyload.core.config.parser import ConfigParser

    stored_config = ConfigParser(str(tmp_path / "upstream"))
    stored_config.config["general"]["ssl_verify"]["value"] = stored
    stored_config.save()

    config = ConfigParser(str(tmp_path / "upstream"))

    assert config.get("general", "ssl_verify") == loaded


USERSCRIPT = "js/captcha-interactive.user.js"


def test_app_static_files_are_served_under_the_path_prefix(app_under_path_prefix):
    from werkzeug.test import Client

    client = Client(app_under_path_prefix)

    assert client.get(f"/pyload/static/{USERSCRIPT}").status_code == 200
    assert client.get(f"/static/{USERSCRIPT}").status_code == 404
    with app_under_path_prefix.test_request_context():
        assert app_under_path_prefix.url_for("static", filename=USERSCRIPT) == (
            f"/pyload/static/{USERSCRIPT}"
        )


def test_app_static_files_are_served_from_the_root_without_path_prefix(app, client):
    assert client.get(f"/static/{USERSCRIPT}").status_code == 200
    assert client.get(f"/pyload/static/{USERSCRIPT}").status_code == 404
    with app.test_request_context():
        assert app.url_for("static", filename=USERSCRIPT) == f"/static/{USERSCRIPT}"


def test_theme_stored_by_an_upstream_install_is_ignored(tmp_path):
    from pyload.core.config.parser import ConfigParser

    stored_config = ConfigParser(str(tmp_path / "upstream"))
    stored_config.config["webui"]["theme"] = {
        "type": "modern;pyplex",
        "desc": "Theme",
        "value": "pyplex",
    }
    stored_config.config["webui"]["port"]["value"] = 8123
    stored_config.save()

    config = ConfigParser(str(tmp_path / "upstream"))

    assert "theme" not in config.config["webui"]
    assert config.get("webui", "port") == 8123


@pytest.mark.parametrize(
    "path", ["/json/status", "/web/_themes/modern/css/base.css"]
)
def test_old_ui_routes_are_gone(user_client, path):
    response = user_client.get(path)

    assert response.status_code == 404


def test_login_page_uses_nova_assets(anonymous_client):
    response = anonymous_client.get("/login")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert "/web/_themes/nova/vendor/htmx/htmx.min.js" in html
    assert "/web/_themes/nova/vendor/idiomorph/idiomorph-ext.min.js" in html
    assert "jquery" not in html.lower()
    assert 'name="username"' in html
    assert 'name="password"' in html


def test_login_page_hides_navigation_for_anonymous_users(anonymous_client):
    html = anonymous_client.get("/login").get_data(as_text=True)

    assert 'class="site-nav"' not in html
    assert 'id="status"' not in html


def test_failed_login_shows_error(anonymous_client):
    response = anonymous_client.post(
        "/login", data={"username": USERNAME, "password": "wrong password"}
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "notice-error" in html


def test_static_files_are_served(anonymous_client):
    for path in (
        "css/app.css",
        "js/app.js",
        "vendor/htmx/htmx.min.js",
        "img/favicon.ico",
    ):
        response = anonymous_client.get(f"/web/_themes/nova/{path}")
        assert response.status_code == 200, path


def test_dashboard_renders_layout_and_polling_fragments(user_client):
    response = user_client.get("/dashboard")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'class="site-nav"' in html
    assert 'href="/dashboard" aria-current="page"' in html
    assert 'hx-get="/fragments/status"' in html
    assert 'hx-get="/fragments/downloads"' in html
    assert 'name="csrf-token"' in html
    assert "bootstrap" not in html.lower()


def test_layout_has_skip_link_and_labelled_dialogs(user_client):
    html = user_client.get("/dashboard").get_data(as_text=True)

    body = html[html.index("<body") :]
    assert body.index('class="skip-link" href="#main"') < body.index("<header")
    assert '<main id="main" class="site-main" tabindex="-1">' in html
    assert (
        '<dialog id="add-package" class="dialog" aria-labelledby="add-package-title">'
        in html
    )
    assert '<h2 id="add-package-title">' in html
    assert 'aria-labelledby="captcha-title"' in html


def test_layout_links_app_icons(anonymous_client):
    html = anonymous_client.get("/login").get_data(as_text=True)

    assert (
        '<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">'
        in html
    )
    assert (
        '<meta name="theme-color" content="#1a202a" media="(prefers-color-scheme: dark)">'
        in html
    )
    assert '<link rel="manifest" href="/manifest.json">' in html
    touch_icon = re.search(r'<link rel="apple-touch-icon" href="([^"]+)">', html).group(
        1
    )
    response = anonymous_client.get(touch_icon)
    assert response.status_code == 200
    assert response.mimetype == "image/png"


def test_service_worker_knows_the_page_for_an_unreachable_server(anonymous_client):
    worker = anonymous_client.get("/sw.js")
    offline_page = anonymous_client.get("/offline")

    assert worker.mimetype == "text/javascript"
    assert 'const OFFLINE_URL = "/offline";' in worker.get_data(as_text=True)
    assert "<h1>Server not reachable</h1>" in offline_page.get_data(as_text=True)


def test_manifest_lists_nova_icons(anonymous_client):
    response = anonymous_client.get("/manifest.json")
    manifest = response.get_json(force=True)

    assert response.status_code == 200
    assert response.mimetype == "application/manifest+json"
    assert manifest["name"] == "pyLoadarr"
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/dashboard"
    assert manifest["scope"] == "/"
    assert [icon["sizes"] for icon in manifest["icons"]] == [
        "192x192",
        "512x512",
        "512x512",
    ]
    assert manifest["icons"][2]["purpose"] == "maskable"
    for icon in manifest["icons"]:
        assert icon["src"].startswith("/web/_themes/nova/img/")
        icon_response = anonymous_client.get(icon["src"])
        assert icon_response.status_code == 200
        assert icon_response.mimetype == "image/png"


def _text(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _tile_texts(html):
    tiles = re.findall(r'<(?:a|div) class="tile".*?</(?:a|div)>', html, re.DOTALL)
    return [" ".join(unescape(re.sub(r"<[^>]+>", " ", tile)).split()) for tile in tiles]


def test_dashboard_shows_the_overview(user_client):
    html = user_client.get("/dashboard").get_data(as_text=True)

    assert 'hx-get="/fragments/overview"' in html
    assert html.index('id="overview"') < html.index('id="downloads"')


def test_overview_sums_up_queue_and_collector(user_client, pyload_core, monkeypatch):
    from pyload.core.datatypes.data import PackageData

    def package(pid, **counts):
        return PackageData(pid=pid, name=f"p{pid}", folder="", site="", password="", dest=0, order=pid, **counts)

    queue = [
        package(1, linksdone=2, linkstotal=5, sizedone=1024, sizetotal=4096),
        package(2, linksdone=1, linkstotal=1, sizedone=1024, sizetotal=1024),
    ]
    collector = [package(3, linksdone=None, linkstotal=4, sizedone=None, sizetotal=2048)]
    monkeypatch.setattr(pyload_core.api, "get_queue", lambda: queue)
    monkeypatch.setattr(pyload_core.api, "get_collector", lambda: collector)
    monkeypatch.setattr(pyload_core.api, "free_space", lambda: 3 * 1024**3)

    response = user_client.get("/fragments/overview")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.lstrip().startswith('<section id="overview"')
    assert _tile_texts(html) == [
        "Downloads 3 / 6 links 2.00 KiB / 5.00 KiB \u00b7 2 packages",
        "Speed 0.00 B/s Last 30 minutes, up to 0.00 B/s",
        "Link Grabber 1 package 4 links \u00b7 2.00 KiB",
        "Free space 3.00 GiB Downloaded files",
    ]
    assert '<progress class="package-progress" max="6" value="3"' in html


def _attention_chips(html):
    chips = re.findall(
        r'<li><a href="([^"]+)"(?: class="([^"]+)")?>(.*?)</a></li>', html
    )
    return [(href, tone, re.sub(r"<[^>]+>", "", label)) for href, tone, label in chips]


@pytest.mark.parametrize(
    "link_counts, attention",
    [
        (
            [
                (1, 8, 2),
                (1, 0, 1),
                (2, 0, 3),
                (2, 9, 1),
                (3, 1, 1),
                (4, 6, 1),
                (4, 9, 1),
                (5, 3, 4),
                (5, 9, 1),
            ],
            [
                ("/queue?state=failed", "", "1 package failed"),
                ("/queue?state=stopped", "attention-stopped", "1 package stopped"),
                ("/collector?state=failed", "", "2 packages failed in Link Grabber"),
            ],
        ),
        (
            [(1, 9, 1)],
            [("/queue?state=stopped", "attention-stopped", "1 package stopped")],
        ),
        ([(1, 0, 3), (2, 12, 1), (3, 2, 1), (4, 3, 1), (5, 4, 1)], []),
    ],
)
def test_overview_points_to_the_packages_with_failed_or_stopped_links(
    user_client, pyload_core, monkeypatch, link_counts, attention
):
    from pyload.core.datatypes.data import PackageData

    def packages(*package_ids):
        return [
            PackageData(
                pid=pid, name=f"p{pid}", folder="", site="", password="", dest=0, order=pid
            )
            for pid in package_ids
        ]

    monkeypatch.setattr(pyload_core.api, "get_queue", lambda: packages(1, 2))
    monkeypatch.setattr(pyload_core.api, "get_collector", lambda: packages(3, 4, 5))
    monkeypatch.setattr(pyload_core.db, "get_link_status_counts", lambda: link_counts)

    html = user_client.get("/fragments/overview").get_data(as_text=True)

    assert _attention_chips(html) == attention
    assert ('id="attention"' in html) == bool(attention)


def test_overview_hides_free_space_without_status_permission(list_only_client):
    html = list_only_client.get("/fragments/overview").get_data(as_text=True)

    assert "Downloads" in html
    assert "Free space" not in html


@pytest.mark.parametrize(
    "waiting, download, queue_runs, time_left",
    [
        ((8192, 0), {}, True, "00:00:05 left"),
        ((8192, 1), {}, True, "more than 00:00:05 left"),
        ((8192, 0), {"size": 0, "bleft": 0}, True, "more than 00:00:04 left"),
        ((8192, 0), {}, False, "00:00:01 left"),
        ((0, 0), {"size": 0, "bleft": 0}, True, None),
    ],
    ids=[
        "every size is known",
        "queued link without size",
        "download without size",
        "no other download starts",
        "no size is known",
    ],
)
def test_overview_tells_how_long_the_queue_takes_at_its_speed(
    user_client, pyload_core, monkeypatch, waiting, download, queue_runs, time_left
):
    from pyload.core.datatypes.enums import DownloadStatus

    downloads = [
        _download(1, 1, **download),
        _download(2, 1, status=DownloadStatus.DECRYPTING, size=0),
    ]
    status = pyload_core.api.status_server().model_copy(
        update={"speed": 2048, "download": queue_runs}
    )
    monkeypatch.setattr(pyload_core.api, "status_downloads", lambda: downloads)
    monkeypatch.setattr(pyload_core.api, "status_server", lambda: status)
    monkeypatch.setattr(pyload_core.db, "get_waiting_sizes", lambda: waiting)

    html = user_client.get("/fragments/overview").get_data(as_text=True)

    shown = filter(None, ["Speed 2.00 KiB/s", time_left, "Last 30 minutes"])
    assert " ".join(shown) in _tile_texts(html)[1]


def test_waiting_sizes_are_those_of_the_links_that_downloads_will_start(
    pyload_core, add_collector_package
):
    #: Other tests leave packages in the queue of the core they share
    bytes_before, unsized_before = pyload_core.db.get_waiting_sizes()
    add_collector_package("nova collected")
    package_id = add_collector_package(
        links=[*PACKAGE_LINKS, "http://localhost/nova-d.bin"]
    )
    pyload_core.api.move_packages(1, [package_id])
    sized, unsized, loading, failed = _link_ids(pyload_core, package_id)
    _store_link(pyload_core, sized, "queued", 8192)
    _store_link(pyload_core, unsized, "queued", 0)
    _store_link(pyload_core, loading, "downloading", 4096)
    _store_link(pyload_core, failed, "failed", 1024)

    bytes_after, unsized_after = pyload_core.db.get_waiting_sizes()

    assert (bytes_after - bytes_before, unsized_after - unsized_before) == (8192, 1)


@pytest.fixture
def speed_history(pyload_core):
    return pyload_core.addon_manager.plugin_map["SpeedHistory"]


def test_overview_draws_the_speed_of_the_last_half_hour_up_to_now(
    user_client, pyload_core, monkeypatch, speed_history
):
    status = pyload_core.api.status_server().model_copy(update={"speed": 2048})
    monkeypatch.setattr(pyload_core.api, "status_server", lambda: status)
    monkeypatch.setattr(speed_history, "speeds", [0] * 178 + [512, 1024])

    html = user_client.get("/fragments/overview").get_data(as_text=True)

    line = " ".join([*(f"{x},100" for x in range(178)), "178,75", "179,50", "180,0"])
    assert '<svg class="sparkline" viewBox="0 0 180 100"' in html
    assert f'<polyline points="{line}"/>' in html
    assert f'<polygon points="0,100 {line} 180,100"/>' in html
    assert "Last 30 minutes, up to 2.00 KiB/s" in _tile_texts(html)[1]


def test_overview_draws_no_speed_while_the_addon_is_off(
    user_client, pyload_core, speed_history
):
    speed_history.activate()
    pyload_core.addon_manager.deactivate_addon("SpeedHistory")
    try:
        html = user_client.get("/fragments/overview").get_data(as_text=True)
    finally:
        pyload_core.addon_manager.activate_addon("SpeedHistory")

    assert _tile_texts(html)[1] == "Speed 0.00 B/s"
    assert speed_history.periodical.stopped


def test_overview_points_to_accounts_that_are_invalid_expired_or_about_to_expire(
    user_client, pyload_core, monkeypatch
):
    day = 24 * 3600
    now = time.time()
    accounts = {
        "ZorblaxShare": {
            "rejected": {"valid": False, "validuntil": None},
            "expired": {"valid": True, "validuntil": now - day},
            "lapsed": {"valid": True, "validuntil": now - 30 * day},
        },
        "QuuxLoad": {
            "soon": {"valid": True, "validuntil": now + 6 * day},
            "later": {"valid": True, "validuntil": now + 8 * day},
            "unlimited": {"valid": True, "validuntil": -1},
            "not asked yet": {"valid": True},
            "being added": {"valid": None, "validuntil": None},
        },
    }
    monkeypatch.setattr(pyload_core.account_manager, "accounts", accounts)

    html = user_client.get("/fragments/overview").get_data(as_text=True)

    assert _attention_chips(html) == [
        ("/settings?tab=accounts", "", "1 account not valid"),
        ("/settings?tab=accounts", "", "2 accounts expired"),
        ("/settings?tab=accounts", "attention-soon", "1 account expires within a week"),
    ]


def test_overview_keeps_the_accounts_from_who_cannot_open_them(
    list_only_client, pyload_core, monkeypatch
):
    accounts = {"ZorblaxShare": {"rejected": {"valid": False, "validuntil": None}}}
    monkeypatch.setattr(pyload_core.account_manager, "accounts", accounts)

    html = list_only_client.get("/fragments/overview").get_data(as_text=True)

    assert 'id="attention"' not in html


@pytest.fixture
def activity_log(pyload_core, monkeypatch):
    monkeypatch.setattr(
        "pyload.plugins.addons.ActivityLog.time",
        SimpleNamespace(time=lambda: 1930478400),
    )
    pyload_core.db.del_storage("ActivityLog", "entries")
    yield pyload_core.addon_manager.plugin_map["ActivityLog"]
    pyload_core.db.del_storage("ActivityLog", "entries")


def _activity_texts(html):
    entries = re.findall(r'<li class="activity-entry">.*?</li>', html, re.DOTALL)
    return [
        " ".join(unescape(re.sub(r"<[^>]+>", " ", entry)).split()) for entry in entries
    ]


def test_dashboard_lists_the_recent_activity(user_client, activity_log):
    report = SimpleNamespace(id=0, name="Quux Report")
    station = SimpleNamespace(id=0, name="Zorblax Station S01")
    season = Path("/library/Zorblax Station/Season 01")

    def offline(pypack, name):
        return SimpleNamespace(
            name=name,
            error="",
            package=lambda: pypack,
            get_status_name=lambda: "offline",
        )

    activity_log.package_finished(report)
    for episode in ("e01", "e02", "e01"):
        activity_log.download_failed(offline(station, f"zorblax.{episode}.mkv"))
    activity_log.download_failed(offline(report, "quux.pdf"))
    activity_log.media_library_moved(station, [season / "e03.mkv", season / "e03.srt"])
    for file in ("quux.pdf", "quux.epub", "quux.pdf"):
        activity_log.media_library_not_moved(report, f"Already exists: /library/{file}")
    activity_log.package_extracted(report)
    activity_log.package_extract_failed(station)

    html = user_client.get("/dashboard").get_data(as_text=True)

    assert 'hx-get="/fragments/activity"' in html
    assert html.index('id="downloads"') < html.index('id="activity"')
    noon = "2031-03-05 12:00 UTC"
    assert _activity_texts(html) == [
        f"{noon} Extraction failed Zorblax Station S01",
        f"{noon} Extracted Quux Report",
        f"{noon} Not moved to library Quux Report 2 files Already exists: /library/quux.pdf",
        f"{noon} Moved to library Zorblax Station S01 2 files {season}",
        f"{noon} Failed Quux Report quux.pdf: offline",
        f"{noon} Failed Zorblax Station S01 2 links zorblax.e01.mkv: offline",
        f"{noon} Finished Quux Report",
    ]
    assert re.findall(r'class="badge badge-(\w+)"', html.split('id="activity"')[1]) == [
        "danger",
        "ok",
        "danger",
        "ok",
        "danger",
        "danger",
        "ok",
    ]
    assert '<time datetime="2031-03-05T12:00:00+00:00" data-local-time>' in html


def test_activity_links_a_package_to_its_list_while_it_is_there(
    user_client, pyload_core, activity_log, add_collector_package
):
    from pyload.core.datatypes.enums import Destination

    collected, queued, deleted = (
        add_collector_package(name)
        for name in ("Quux Report", "Zorblax Station S01", "Glorptown Chronicles S02")
    )
    pyload_core.api.move_packages(Destination.QUEUE, [queued])
    for package_id in (collected, queued, deleted):
        activity_log.package_finished(pyload_core.files.get_package(package_id))
    pyload_core.files.delete_package(deleted)
    kept_from_before = {"kind": "finished", "name": "Blarp Tapes", "time": 1930478400}
    activity_log.db.store(
        "entries",
        [*activity_log.db.retrieve("entries"), kept_from_before | {"count": 1, "detail": ""}],
    )

    html = user_client.get("/fragments/activity").get_data(as_text=True)

    names = r'<(a|span) class="activity-name"(?: href="([^"]*)")?>([^<]*)<'
    assert re.findall(names, html) == [
        ("span", "", "Glorptown Chronicles S02"),
        ("a", f"/queue?expanded={queued}#package-{queued}", "Zorblax Station S01"),
        ("a", f"/collector?expanded={collected}#package-{collected}", "Quux Report"),
        ("span", "", "Blarp Tapes"),
    ]


def test_activity_does_not_link_the_package_that_got_the_id_of_a_deleted_one(
    user_client, activity_log, add_collector_package
):
    #: The core gives the ids of deleted packages again after a restart
    reused_id = add_collector_package("Quux Report")
    of_deleted = {"kind": "finished", "name": "Zorblax Station S01", "package": reused_id}
    activity_log.db.store(
        "entries", [of_deleted | {"time": 1930478400, "count": 1, "detail": ""}]
    )

    html = user_client.get("/fragments/activity").get_data(as_text=True)

    assert '<span class="activity-name">Zorblax Station S01</span>' in html


def test_activity_fragment_says_when_nothing_has_happened(user_client, activity_log):
    response = user_client.get("/fragments/activity")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.lstrip().startswith('<section id="activity"')
    assert "Nothing has happened yet" in html


def test_dashboard_has_no_activity_while_the_addon_is_off(user_client, pyload_core):
    pyload_core.addon_manager.deactivate_addon("ActivityLog")
    html = user_client.get("/dashboard").get_data(as_text=True)
    fragment = user_client.get("/fragments/activity").get_data(as_text=True)
    pyload_core.addon_manager.activate_addon("ActivityLog")

    assert 'id="activity"' not in html
    assert fragment.strip() == ""


def test_status_fragment(user_client):
    response = user_client.get("/fragments/status")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.lstrip().startswith('<section id="status"')
    assert 'hx-swap="morph:outerHTML"' in html
    assert "<html" not in html
    assert re.search(
        r"Queue: \d+ active \u00b7 \d+ queued \u00b7 \d+ total", _text(html)
    )


def test_downloads_fragment_shows_empty_state(user_client):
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
        "/fragments/activity",
        "/fragments/packages/queue",
        "/fragments/packages/1/edit",
        "/fragments/captcha",
    ],
)
def test_fragments_send_anonymous_users_to_login(anonymous_client, path):
    response = anonymous_client.get(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_error_page(user_client):
    response = user_client.get("/this-page-does-not-exist")
    html = response.get_data(as_text=True)

    assert response.status_code == 404
    assert "/web/_themes/nova/css/app.css" in html
    assert "Error 404" in html


def test_logout_page(signed_in_client):
    client = signed_in_client
    assert client.get("/fragments/status").status_code == 200

    assert client.get("/logout").status_code == 405
    response = client.post("/logout")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/web/_themes/nova/css/app.css" in html
    assert client.get("/fragments/status").status_code == 401


def test_downloads_fragment_lists_active_downloads(
    user_client, pyload_core, monkeypatch, add_collector_package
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
        package_id=999999,
        package_name="My package",
        plugin="MegaCoNz",
        info="",
    )
    extracted = download.model_copy(
        update={"fid": 2, "status": DownloadStatus.PROCESSING}
    )
    collected = add_collector_package("nova folder")
    decrypted = download.model_copy(
        update={
            "fid": 3,
            "status": DownloadStatus.DECRYPTING,
            "package_id": collected,
            "package_name": "nova folder",
        }
    )
    monkeypatch.setattr(
        pyload_core.api, "status_downloads", lambda: [download, extracted, decrypted]
    )

    html = user_client.get("/fragments/downloads").get_data(as_text=True)

    assert "Ünïcode &lt;file&gt;.zip" in html
    assert '<progress class="download-progress" max="100" value="75"' in html
    assert 'aria-label="Progress: Ünïcode &lt;file&gt;.zip"' in html
    assert "<span>75%</span>" in html
    assert "<dt>Progress</dt>" not in html
    assert "2.00 KiB/s" in html
    assert '<a href="/queue?expanded=999999#package-999999">My package</a>' in html
    assert (
        f'<a href="/collector?expanded={collected}#package-{collected}">nova folder</a>'
        in html
    )
    assert 'hx-post="/fragments/downloads/1/stop"' in html
    assert "/fragments/downloads/2/stop" not in html
    assert 'class="empty"' not in html


def test_pause_and_resume(user_client, pyload_core):
    html = user_client.post("/fragments/server/pause").get_data(as_text=True)

    assert pyload_core.thread_manager.pause is True
    assert html.lstrip().startswith('<section id="status"')
    assert _queue_state(html) == "Paused"
    assert 'id="server-resume"' in html
    assert 'id="server-pause"' not in html

    html = user_client.post("/fragments/server/resume").get_data(as_text=True)

    assert pyload_core.thread_manager.pause is False
    assert _queue_state(html) == "Running"
    assert 'id="server-pause"' in html


def _queue_state(html):
    state = re.search(r'<span id="queue-state".*?</span>(.*?)</span>\s*<span', html, re.S)
    return " ".join(re.sub(r"<[^>]+>", "", state.group(1)).split())


def test_status_says_that_free_space_paused_the_queue(
    user_client, pyload_core, monkeypatch
):
    manager = pyload_core.thread_manager
    monkeypatch.setattr(manager, "pause", True)
    monkeypatch.setattr(manager, "paused_by_free_space", True)

    html = user_client.get("/fragments/status").get_data(as_text=True)

    assert _queue_state(html) == "Paused: not enough free space"
    assert 'id="server-resume"' in html


def test_status_does_not_blame_the_free_space_for_a_pause_by_hand(
    user_client, pyload_core, monkeypatch
):
    monkeypatch.setattr(pyload_core.thread_manager, "pause", True)
    monkeypatch.setattr(pyload_core.api, "free_space", lambda: 0)

    html = user_client.get("/fragments/status").get_data(as_text=True)

    assert _queue_state(html) == "Paused"


def test_status_says_that_the_download_time_paused_the_queue(
    user_client, pyload_core, monkeypatch
):
    monkeypatch.setattr(pyload_core.thread_manager, "pause", False)
    monkeypatch.setattr(pyload_core.api, "is_time_download", lambda: False)

    html = user_client.get("/fragments/status").get_data(as_text=True)

    assert _queue_state(html) == "Paused: outside the download time"
    assert 'id="server-pause"' in html


def _links_in_work(count):
    from pyload.core.datatypes.pyfile import PyFile

    return [
        PyFile(
            SimpleNamespace(cache={}), number, "", "s01e01.mkv", 0, 12, "", "", 1, 0
        )
        for number in range(count)
    ]


def _download_threads(count):
    return [SimpleNamespace(active=pyfile) for pyfile in _links_in_work(count)]


def test_paused_status_counts_the_downloads_that_still_run(
    user_client, pyload_core, monkeypatch
):
    manager = pyload_core.thread_manager
    monkeypatch.setattr(manager, "pause", True)
    monkeypatch.setattr(manager, "threads", _download_threads(1))
    one = user_client.get("/fragments/status").get_data(as_text=True)
    monkeypatch.setattr(manager, "threads", _download_threads(2))
    two = user_client.get("/fragments/status").get_data(as_text=True)
    monkeypatch.setattr(manager, "pause", False)
    running = user_client.get("/fragments/status").get_data(as_text=True)

    assert _queue_state(one) == "Paused 1 download still runs"
    assert _queue_state(two) == "Paused 2 downloads still run"
    assert _queue_state(running) == "Running"


def test_stop_queue_is_offered_while_downloads_run(
    user_client, pyload_core, monkeypatch
):
    manager = pyload_core.thread_manager
    idle = user_client.get("/fragments/status").get_data(as_text=True)
    monkeypatch.setattr(manager, "threads", _download_threads(1))
    running = user_client.get("/fragments/status").get_data(as_text=True)
    monkeypatch.setattr(manager, "pause", True)
    paused = user_client.get("/fragments/status").get_data(as_text=True)

    assert 'id="server-stop"' not in idle
    assert 'id="server-stop"' in running
    assert 'id="server-stop"' in paused
    assert 'hx-confirm="Stop the queue? Running downloads are stopped' in running
    assert "Abort Downloads" not in running


def test_link_that_is_only_decrypted_or_extracted_is_no_running_download(
    user_client, pyload_core, monkeypatch
):
    manager = pyload_core.thread_manager
    decrypter = SimpleNamespace(get_active_files=lambda: _links_in_work(1))
    monkeypatch.setattr(manager, "local_threads", [decrypter])
    monkeypatch.setattr(manager, "pause", True)

    html = user_client.get("/fragments/status").get_data(as_text=True)

    assert "<b>1</b> <span class=\"status-label\">active</span>" in html
    assert _queue_state(html) == "Paused"
    assert 'id="server-stop"' not in html


@pytest.mark.parametrize("granted", ["MODIFY", "STATUS"])
def test_stop_queue_needs_the_status_and_the_modify_permission(
    list_only_client, app, pyload_core, monkeypatch, granted
):
    from pyload.core.api import Perms, Role

    permission = Perms.LIST | Perms[granted]
    with app.app_context():
        pyload_core.api.set_user_permission("nova_list_only", permission, Role.USER)
        may_call_the_api = pyload_core.api.is_authorized(
            "stop_queue", {"role": Role.USER, "permission": permission}
        )
    monkeypatch.setattr(pyload_core.thread_manager, "threads", _download_threads(1))
    calls = _record_calls(monkeypatch, pyload_core.api, "stop_queue")

    html = list_only_client.get("/fragments/status").get_data(as_text=True)
    response = list_only_client.post("/fragments/server/stop")

    assert 'id="server-stop"' not in html
    assert response.status_code == 403
    assert calls == []
    assert may_call_the_api is False


@pytest.mark.parametrize(
    "action, section",
    [("toggle-reconnect", "reconnect"), ("toggle-proxy", "proxy")],
)
def test_toggles_flip_the_setting(user_client, pyload_core, action, section):
    original = pyload_core.config.get(section, "enabled")

    user_client.post(f"/fragments/server/{action}")
    assert pyload_core.config.get(section, "enabled") is not original

    user_client.post(f"/fragments/server/{action}")
    assert pyload_core.config.get(section, "enabled") is original


def test_stop_calls_the_api(user_client, pyload_core, monkeypatch):
    calls = []
    monkeypatch.setattr(pyload_core.api, "stop_queue", lambda: calls.append("stop"))

    response = user_client.post("/fragments/server/stop")

    assert response.status_code == 200
    assert calls == ["stop"]


@pytest.fixture
def stored_limits(pyload_core):
    config = pyload_core.config
    stored = {
        option: config.get("download", option) for option in ("max_downloads", "chunks")
    }
    yield stored
    for option, value in stored.items():
        config.set("download", option, value)


def test_status_shows_the_download_limits(user_client, pyload_core, stored_limits):
    pyload_core.config.set("download", "max_downloads", 5)
    pyload_core.config.set("download", "chunks", 2)
    limited = user_client.get("/fragments/status").get_data(as_text=True)
    pyload_core.config.set("download", "chunks", -1)
    unlimited = user_client.get("/fragments/status").get_data(as_text=True)

    assert 'id="limits-open"' in limited
    assert "statusChanged from:body" in limited
    assert '<b title="Maximum parallel downloads">5</b>' in limited
    assert '<b title="Maximum connections for one download">2</b>' in limited
    assert '<b title="Maximum connections for one download">no limit</b>' in unlimited
    assert "Limits: 5 downloads \u00b7 2 connections" in _text(limited)
    assert "Limits: 5 downloads \u00b7 no limit on connections" in _text(unlimited)


def test_limits_dialog_opens_with_the_stored_values(
    user_client, pyload_core, stored_limits
):
    pyload_core.config.set("download", "max_downloads", 5)
    pyload_core.config.set("download", "chunks", 2)

    response = user_client.get("/fragments/limits")
    html = response.get_data(as_text=True)

    assert json.loads(response.headers["HX-Trigger-After-Settle"]) == {
        "openDialog": {"id": "limits"}
    }
    assert 'name="max_downloads" value="5"' in html
    assert 'name="chunks" value="2"' in html


def test_limits_are_saved(user_client, pyload_core, stored_limits):
    response = user_client.post(
        "/fragments/limits", data={"max_downloads": "7", "chunks": "-1"}
    )

    events = json.loads(response.headers["HX-Trigger"])
    assert pyload_core.config.get("download", "max_downloads") == 7
    assert pyload_core.config.get("download", "chunks") == -1
    assert events["closeDialog"] == {"id": "limits"}
    assert events["statusChanged"] is True
    assert events["showToast"]["message"] == "Limits saved"


@pytest.mark.parametrize(
    "max_downloads, chunks, error",
    [
        ("0", "3", "Enter 1 or more parallel downloads."),
        ("", "3", "Enter 1 or more parallel downloads."),
        ("2", "0", "Enter 1 or more connections, or -1 for no limit."),
        ("2", "many", "Enter 1 or more connections, or -1 for no limit."),
    ],
)
def test_limits_out_of_range_are_not_saved(
    user_client, pyload_core, stored_limits, max_downloads, chunks, error
):
    response = user_client.post(
        "/fragments/limits", data={"max_downloads": max_downloads, "chunks": chunks}
    )
    html = response.get_data(as_text=True)

    assert error in html
    assert f'name="max_downloads" value="{max_downloads}"' in html
    assert f'name="chunks" value="{chunks}"' in html
    assert "HX-Trigger" not in response.headers
    assert pyload_core.config.get("download", "max_downloads") == stored_limits["max_downloads"]
    assert pyload_core.config.get("download", "chunks") == stored_limits["chunks"]


def test_limits_are_only_shown_without_the_settings_permission(
    list_only_client, pyload_core, stored_limits
):
    client = list_only_client
    limits = {"max_downloads": "7", "chunks": "7"}

    status = client.get("/fragments/status").get_data(as_text=True)

    assert 'id="limits-shown"' in status
    assert 'id="limits-open"' not in status
    assert '<dialog id="limits"' not in client.get("/dashboard").get_data(as_text=True)
    assert client.get("/fragments/limits").status_code == 403
    assert client.post("/fragments/limits", data=limits).status_code == 403
    assert pyload_core.config.get("download", "chunks") == stored_limits["chunks"]


def test_unknown_server_action_is_not_found(user_client):
    assert user_client.post("/fragments/server/shutdown").status_code == 404


def test_server_actions_reject_get(user_client):
    assert user_client.get("/fragments/server/pause").status_code == 405


def test_stop_download_calls_the_api(user_client, pyload_core, monkeypatch):
    stopped = []
    monkeypatch.setattr(pyload_core.api, "stop_files", stopped.append)

    response = user_client.post("/fragments/downloads/42/stop")

    assert response.status_code == 200
    assert stopped == [[42]]
    assert (
        response.get_data(as_text=True).lstrip().startswith('<section id="downloads"')
    )


@pytest.mark.parametrize(
    "path",
    [
        "/fragments/server/pause",
        "/fragments/downloads/1/stop",
        "/fragments/packages",
        "/fragments/packages/queue/delete",
        "/fragments/packages/queue/1/delete",
        "/fragments/packages/queue/files/1/delete",
        "/fragments/packages/1/edit",
        "/fragments/captcha",
    ],
)
def test_actions_send_anonymous_users_to_login(anonymous_client, path):
    response = anonymous_client.post(path)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_actions_require_their_permission(list_only_client):
    client = list_only_client

    assert client.get("/fragments/status").status_code == 200
    assert client.post("/fragments/server/pause").status_code == 403
    assert client.post("/fragments/server/stop").status_code == 403
    assert client.post("/fragments/downloads/1/stop").status_code == 403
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


def test_dashboard_contains_add_package_dialog(user_client):
    html = user_client.get("/dashboard").get_data(as_text=True)

    assert 'data-open-dialog="add-package"' in html
    assert '<dialog id="add-package"' in html
    assert 'hx-post="/fragments/packages"' in html
    assert 'hx-encoding="multipart/form-data"' in html


def _packages_named(pyload_core, name):
    packages = pyload_core.api.get_queue() + pyload_core.api.get_collector()
    return [package for package in packages if package.name == name]


def test_add_package_to_queue(user_client, pyload_core):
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


def test_add_package_to_collector(user_client, pyload_core):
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


def test_add_package_with_container_uses_file_name(user_client, pyload_core):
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
        assert response.headers["HX-Reswap"] == "outerHTML"

        (package,) = _packages_named(pyload_core, filename)
        (link,) = pyload_core.api.get_package_data(package.pid).links
        assert link.url.endswith(os.path.join("upload", filename))
        assert os.path.isfile(link.url)
    finally:
        pyload_core.api.delete_packages(
            [p.pid for p in _packages_named(pyload_core, filename)]
        )


@pytest.mark.parametrize(
    "filename, stored_name",
    [
        ("файл.dlc", r"upload-[0-9a-f]{8}\.dlc"),
        ("日本語", r"upload-[0-9a-f]{8}"),
        ("..", r"upload-[0-9a-f]{8}"),
        ("my links.final.dlc", r"my_links\.final\.dlc"),
    ],
)
def test_container_with_unusual_name_is_stored_safely(
    user_client, pyload_core, filename, stored_name
):
    response = user_client.post(
        "/fragments/packages",
        data={"container": (io.BytesIO(b"not a real container"), filename)},
        content_type="multipart/form-data",
    )
    try:
        assert response.status_code == 200

        (package,) = _packages_named(pyload_core, filename)
        (link,) = pyload_core.api.get_package_data(package.pid).links
        assert re.fullmatch(stored_name, os.path.basename(link.url))
        assert os.path.dirname(link.url).endswith("upload")
        assert os.path.isfile(link.url)
    finally:
        pyload_core.api.delete_packages(
            [p.pid for p in _packages_named(pyload_core, filename)]
        )


def test_add_package_validation_error_keeps_morphing_the_form(user_client):
    response = user_client.post("/fragments/packages", data={"name": "no links"})

    assert "HX-Reswap" not in response.headers


def test_add_package_validation_keeps_input(user_client, pyload_core):
    before = len(pyload_core.api.get_queue())

    response = user_client.post(
        "/fragments/packages", data={"name": "only a name", "links": ""}
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "HX-Trigger" not in response.headers
    assert 'class="notice notice-error"' in html
    assert "only a name" in html
    assert len(pyload_core.api.get_queue()) == before


def _duplicates(html):
    return re.findall(
        r'<li><span class="duplicate-link">([^<]+)</span> <span class="hint">([^<]+)</span></li>',
        html,
    )


def _choices(html):
    buttons = re.findall(r'<button type="submit" id="add-package-[^>]+>', html)
    return [re.findall(r'(?:id|value)="([^"]*)"', button) for button in buttons]


NEW_ONLY = ["add-package-new", "skip"]
ALL_LINKS = ["add-package-all", "add"]


def test_add_package_asks_about_links_that_are_already_there(
    user_client, pyload_core, add_collector_package
):
    add_collector_package("nova <first>", ["http://localhost/one.bin"])
    gone = add_collector_package("nova gone", ["http://localhost/loaded-before.bin"])
    pyfile = pyload_core.files.get_file(_link_ids(pyload_core, gone)[0])
    pyload_core.files.remember_finished(pyfile)
    pyfile.release()
    pyload_core.files.delete_package(gone)
    partly_new = base64.b64encode(b"http://localhost/two.bin http://localhost/three.bin")
    links = [
        "http://localhost/two.bin",
        base64.b64encode(b"http://localhost/one.bin").decode(),
        partly_new.decode(),
        "http://localhost/three.bin",
        "http://localhost/two.bin",
        "https://localhost/loaded-before.bin",
    ]

    response = user_client.post(
        "/fragments/packages", data={"name": "nova second", "links": "\n".join(links)}
    )
    html = response.get_data(as_text=True)

    assert "4 links are already there:" in html
    assert _duplicates(html) == [
        ("http://localhost/one.bin", "Link Grabber: nova &lt;first&gt;"),
        ("http://localhost/three.bin", "Twice in these links"),
        ("http://localhost/two.bin", "Twice in these links"),
        (
            "https://localhost/loaded-before.bin",
            f"Loaded on {time.strftime('%Y-%m-%d')}: nova gone",
        ),
    ]
    assert _choices(html) == [NEW_ONLY, ALL_LINKS]
    assert "HX-Trigger" not in response.headers
    assert _packages_named(pyload_core, "nova second") == []


@pytest.mark.parametrize(
    "decision, added",
    [
        ("skip", ["http://localhost/two.bin"]),
        ("add", ["http://localhost/one.bin", "http://localhost/two.bin"] * 2),
    ],
)
def test_add_package_leaves_out_the_links_that_are_already_there_or_adds_them_all(
    user_client, pyload_core, add_collector_package, online_check, decision, added
):
    add_collector_package("nova first", ["http://localhost/one.bin"])
    checked = online_check({})
    links = "\n".join(["http://localhost/one.bin", "http://localhost/two.bin"] * 2)

    response = user_client.post(
        "/fragments/packages",
        data={"links": links, "destination": "collector", "duplicates": decision},
    )
    packages = _packages_named(pyload_core, added[0].rsplit("/", 1)[1].split(".")[0])
    try:
        assert "closeDialog" in json.loads(response.headers["HX-Trigger"])
        assert checked == [[added[0]], 5]
        (package,) = packages
        assert [
            (link.url, link.error)
            for link in pyload_core.api.get_package_data(package.pid).links
        ] == [(url, "") for url in added]
    finally:
        pyload_core.api.delete_packages([package.pid for package in packages])


def test_add_package_asks_again_when_every_link_is_already_there(
    user_client, pyload_core, add_collector_package
):
    add_collector_package("nova first", ["http://localhost/one.bin"])

    html = user_client.post(
        "/fragments/packages",
        data={
            "name": "nova second",
            "links": "http://localhost/one.bin",
            "duplicates": "skip",
        },
    ).get_data(as_text=True)

    assert "1 link is already there:" in html
    assert _choices(html) == [ALL_LINKS]
    assert _packages_named(pyload_core, "nova second") == []


def test_add_package_keeps_the_choice_when_the_package_needs_a_name(
    user_client, add_collector_package, online_check
):
    add_collector_package("nova first", ["https://host.example/file/AbCd123"])
    online_check({})

    html = user_client.post(
        "/fragments/packages",
        data={
            "links": "https://host.example/file/AbCd123\nhttps://host.example/file/EfGh456",
            "duplicates": "skip",
        },
    ).get_data(as_text=True)

    assert "Enter a package name." in html
    assert _choices(html) == [NEW_ONLY, ALL_LINKS]


@pytest.fixture
def online_check(pyload_core, monkeypatch):
    from pyload.core.datatypes.data import OnlineCheck, OnlineStatus

    def answer_with(names, finished=True):
        checked = []

        def check_online_status(urls):
            checked.append(urls)
            return OnlineCheck(rid=5, data={})

        def poll_results(rid):
            checked.append(rid)
            statuses = {
                url: OnlineStatus(
                    name=name, plugin="NovaHoster", packagename="unknown", status=2, size=1
                )
                for url, name in names.items()
            }
            return OnlineCheck(rid=-1 if finished else rid, data=statuses)

        monkeypatch.setattr(pyload_core.api, "check_online_status", check_online_status)
        monkeypatch.setattr(pyload_core.api, "poll_results", poll_results)
        return checked

    return answer_with


@pytest.fixture
def added_package(user_client, pyload_core):
    package_ids = []

    def add(name, links):
        known = {package.pid for package in pyload_core.api.get_collector()}
        response = user_client.post(
            "/fragments/packages",
            data={"name": name, "links": links, "destination": "collector"},
        )
        assert "closeDialog" in json.loads(response.headers["HX-Trigger"])
        (package,) = (
            package
            for package in pyload_core.api.get_collector()
            if package.pid not in known
        )
        package_ids.append(package.pid)
        return package

    yield add
    pyload_core.api.delete_packages(package_ids)


def test_package_without_a_name_is_named_after_its_first_file(
    online_check, added_package
):
    first = "https://host.example/file/AbCd123"
    checked = online_check({first: "Zorblax.Station.S01E01.mkv"})

    package = added_package("", f"{first}\nhttps://host.example/file/EfGh456")

    assert package.name == "Zorblax.Station.S01E01"
    assert package.folder == "Zorblax.Station.S01E01"
    assert checked == [[first], 5]


def test_link_that_does_not_say_its_file_name_needs_a_package_name(
    user_client, pyload_core, online_check
):
    link = "https://host.example/file/AbCd123"
    online_check({})
    before = len(pyload_core.api.get_collector())

    response = user_client.post(
        "/fragments/packages",
        data={"name": "", "links": link, "destination": "collector"},
    )

    html = response.get_data(as_text=True)
    assert "Enter a package name." in html
    assert link in html
    assert len(pyload_core.api.get_collector()) == before


def test_link_with_a_broken_host_is_refused(user_client, pyload_core, monkeypatch):
    added = _record_calls(monkeypatch, pyload_core.api, "add_package")

    response = user_client.post(
        "/fragments/packages",
        data={"name": "Typed name", "links": "http://[bad/Quux.Report.pdf"},
    )

    assert response.status_code == 200
    assert "This link cannot be read: http://[bad/Quux.Report.pdf" in response.get_data(
        as_text=True
    )
    assert added == []


def test_container_link_is_not_checked_before_the_queue_decrypts_it(
    online_check, added_package
):
    checked = online_check({})

    package = added_package("", "https://host.example/files/pack.dlc")

    assert package.name == "pack"
    assert checked == []


def test_base64_encoded_links_name_the_package_after_the_first_file(
    online_check, added_package
):
    link = "https://host.example/files/Quux.Report.2031.pdf"
    links = f"{link}\nhttps://host.example/files/Quux.Notes.pdf"
    checked = online_check({})

    package = added_package("", base64.b64encode(links.encode()).decode())

    assert package.name == "Quux.Report.2031"
    assert checked == [[link], 5]


def test_mega_link_without_a_name_is_named_by_the_plugin(
    pyload_core, monkeypatch, added_package
):
    from pyload.plugins.downloaders.MegaCoNz import MegaCrypto

    key = (11, 22, 33, 44, 55, 66, 77, 88)
    attributes = b'MEGA{"n": "Zorblax.Station.1080p.mkv"}'.ljust(48, b"\0")
    answer = {
        "at": MegaCrypto.base64_encode(
            MegaCrypto.cbc_encrypt(attributes, MegaCrypto.get_cipher_key(key)[0])
        ),
        "s": 700,
    }
    monkeypatch.setattr(
        pyload_core.plugin_manager.get_plugin("MegaCoNz", True),
        "get_url",
        lambda url, get, post: json.dumps([answer]),
    )

    package = added_package(
        "", f"https://mega.nz/file/AbCd1234#{MegaCrypto.a32_to_base64(key)}"
    )

    assert package.name == "Zorblax.Station.1080p"


def test_mega_link_is_asked_for_again_after_the_api_was_busy(
    user_client, pyload_core, monkeypatch, added_package
):
    from pyload.plugins.downloaders.MegaCoNz import MegaCrypto

    key = (11, 22, 33, 44, 55, 66, 77, 88)
    attributes = b'MEGA{"n": "Quux.Report.2031.pdf"}'.ljust(48, b"\0")
    answer = {
        "at": MegaCrypto.base64_encode(
            MegaCrypto.cbc_encrypt(attributes, MegaCrypto.get_cipher_key(key)[0])
        ),
        "s": 9,
    }
    answers = [-3, [answer]]
    monkeypatch.setattr(
        pyload_core.plugin_manager.get_plugin("MegaCoNz", True),
        "get_url",
        lambda url, get, post: json.dumps(answers.pop(0)),
    )
    link = f"https://mega.nz/file/EfGh5678#{MegaCrypto.a32_to_base64(key)}"

    busy = user_client.post(
        "/fragments/packages",
        data={"name": "", "links": link, "destination": "collector"},
    )
    package = added_package("", link)

    assert "Enter a package name." in busy.get_data(as_text=True)
    assert package.name == "Quux.Report.2031"


def test_typed_package_name_wins(online_check, added_package):
    checked = online_check({})

    package = added_package("  Typed name  ", "https://host.example/files/Some_Archive.zip")

    assert package.name == "Typed name"
    assert checked == []


def test_online_check_without_an_answer_is_given_up(
    online_check, added_package, monkeypatch
):
    from pyload.webui.app.blueprints import fragments_blueprint

    clock = [100.0]
    monkeypatch.setattr(
        fragments_blueprint,
        "time",
        SimpleNamespace(
            monotonic=lambda: clock[0],
            sleep=lambda seconds: clock.__setitem__(0, clock[0] + 10 * seconds),
        ),
    )
    checked = online_check({}, finished=False)

    package = added_package("", "https://host.example/files/Some_Archive.zip")

    assert package.name == "Some Archive"
    assert len(checked) == 11


def _page_csrf_token(client):
    html = client.get("/dashboard").get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


@pytest.fixture
def csrf_protected(app):
    app.config.update({"WTF_CSRF_ENABLED": True})
    yield
    app.config.update({"WTF_CSRF_ENABLED": False})


def test_post_needs_csrf_token_from_page(user_client, csrf_protected):
    token = _page_csrf_token(user_client)

    assert user_client.post("/fragments/server/resume").status_code == 400
    response = user_client.post(
        "/fragments/server/resume", headers={"X-CSRFToken": token}
    )
    assert response.status_code == 200


def test_csrf_token_does_not_expire_while_the_page_stays_open(
    user_client, csrf_protected, monkeypatch
):
    from itsdangerous import TimestampSigner

    token = _page_csrf_token(user_client)
    two_hours_later = int(time.time()) + 7200
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: two_hours_later)

    response = user_client.post(
        "/fragments/server/resume", headers={"X-CSRFToken": token}
    )
    assert response.status_code == 200


def test_fragments_hand_out_a_token_that_survives_a_new_secret_key(
    app, user_client, csrf_protected, monkeypatch
):
    token = _page_csrf_token(user_client)
    monkeypatch.setitem(app.config, "SECRET_KEY", "secret key after a restart")

    rejected = user_client.post(
        "/fragments/server/resume", headers={"X-CSRFToken": token}
    )
    assert rejected.status_code == 400

    fresh_token = user_client.get("/fragments/status").headers["X-CSRFToken"]
    response = user_client.post(
        "/fragments/server/resume", headers={"X-CSRFToken": fresh_token}
    )
    assert response.status_code == 200


def test_anonymous_fragment_response_carries_no_csrf_token(anonymous_client):
    response = anonymous_client.get("/fragments/status")

    assert response.status_code == 401
    assert "X-CSRFToken" not in response.headers


COLLECTOR = "/fragments/packages/collector"
QUEUE = "/fragments/packages/queue"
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
            pyload_core.api.add_package(name, links, Destination.COLLECTOR, False)
        )
        return package_ids[-1]

    yield add
    #: tests replace api.delete_packages, the file manager is never replaced
    for package_id in package_ids:
        pyload_core.files.delete_package(package_id)
    pyload_core.files.save()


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


POLLED_FRAGMENTS = [
    "/fragments/status",
    "/fragments/downloads",
    "/fragments/overview",
    "/fragments/activity",
    "/fragments/packages/queue",
    "/fragments/packages/collector",
]


@pytest.mark.parametrize(
    "path, accepted_encoding",
    [(path, "identity") for path in POLLED_FRAGMENTS] + [(COLLECTOR, "gzip")],
)
def test_poll_of_unchanged_fragment_is_answered_without_a_body(
    user_client, package_id, path, accepted_encoding
):
    headers = {"Accept-Encoding": accepted_encoding}
    shown = user_client.get(path, headers=headers)

    response = user_client.get(
        path, headers={**headers, "If-None-Match": shown.headers["ETag"]}
    )

    assert shown.status_code == 200
    assert response.status_code == 304
    assert response.data == b""
    assert "X-CSRFToken" in response.headers


def test_unchanged_compressed_stylesheet_is_answered_without_a_body(anonymous_client):
    headers = {"Accept-Encoding": "zstd"}
    shown = anonymous_client.get("/web/_themes/nova/css/app.css", headers=headers)

    response = anonymous_client.get(
        "/web/_themes/nova/css/app.css",
        headers={**headers, "If-None-Match": shown.headers["ETag"]},
    )

    assert shown.headers["Content-Encoding"] == "zstd"
    assert response.status_code == 304
    assert response.data == b""


EVENTS = "/fragments/events"


@pytest.fixture
def streams(user_client, monkeypatch):
    from pyload.webui.app.blueprints import fragments_blueprint

    monkeypatch.setattr(fragments_blueprint, "CHANGE_CHECK_SECONDS", 0)
    opened = []

    def open_stream():
        opened.append(user_client.get(EVENTS, buffered=False))
        return opened[-1]

    def close_stream(response):
        opened.remove(response)
        response.close()

    yield SimpleNamespace(open=open_stream, close=close_stream)
    for response in opened:
        response.close()


def test_stream_names_everything_first_and_then_what_changed(
    streams, add_collector_package
):
    stream = streams.open()
    chunks = stream.iter_encoded()

    assert stream.mimetype == "text/event-stream"
    assert next(chunks) == (
        b"event: statusChanged\ndata:\n\n"
        b"event: downloadsChanged\ndata:\n\n"
        b"event: packagesChanged\ndata:\n\n"
    )
    assert b"event: alive\ndata:\n\n" in itertools.islice(chunks, 20)

    add_collector_package()

    assert b"event: packagesChanged\ndata:\n\n" in itertools.islice(chunks, 20)


def test_stream_is_turned_away_while_every_slot_is_taken(streams):
    from pyload.webui.app.blueprints import fragments_blueprint

    slots = fragments_blueprint.free_change_streams
    for _ in range(fragments_blueprint.MAX_CHANGE_STREAMS):
        slots.acquire()
    turned_away = streams.open()
    for _ in range(fragments_blueprint.MAX_CHANGE_STREAMS):
        slots.release()

    assert turned_away.status_code == 204


def test_closed_stream_frees_its_slot_and_its_listener_of_the_core(
    streams, pyload_core
):
    from pyload.webui.app.blueprints import fragments_blueprint

    listeners = pyload_core.event_manager.clients
    before = len(listeners)
    statuses = []
    for _ in range(fragments_blueprint.MAX_CHANGE_STREAMS + 1):
        stream = streams.open()
        next(stream.iter_encoded())
        statuses.append((stream.status_code, len(listeners) - before))
        streams.close(stream)

    assert statuses == [(200, 1)] * (fragments_blueprint.MAX_CHANGE_STREAMS + 1)
    assert len(listeners) == before


def test_large_fragment_is_compressed_for_the_poll_that_changed(
    user_client, package_id
):
    response = user_client.get(COLLECTOR, headers={"Accept-Encoding": "gzip"})

    assert response.headers["Content-Encoding"] == "gzip"


def test_poll_of_changed_fragment_is_answered_in_full(
    user_client, add_collector_package
):
    shown = user_client.get(COLLECTOR)
    add_collector_package("nova added since")

    response = user_client.get(
        COLLECTOR, headers={"If-None-Match": shown.headers["ETag"]}
    )

    assert response.status_code == 200
    assert "nova added since" in response.get_data(as_text=True)
    assert response.headers["ETag"] != shown.headers["ETag"]


def test_poll_with_another_selection_is_answered_in_full(user_client, package_id):
    shown = user_client.get(COLLECTOR)

    response = user_client.get(
        COLLECTOR,
        query_string={"selected": package_id},
        headers={"If-None-Match": shown.headers["ETag"]},
    )

    assert response.status_code == 200


def test_action_is_never_answered_as_unchanged(user_client, package_id):
    shown = user_client.get(COLLECTOR)

    response = user_client.post(
        f"{COLLECTOR}/{package_id}/recheck",
        headers={"If-None-Match": shown.headers["ETag"]},
    )

    assert response.status_code == 200
    assert response.data


def _listed_package_ids(html):
    return [int(pid) for pid in re.findall(r'<li id="package-(\d+)"', html)]


def test_search_lists_packages_by_name_or_folder(user_client, pyload_core, add_collector_package):
    by_name = add_collector_package("Nova Holiday Photos")
    pyload_core.api.set_package_data(by_name, {"_folder": "nova-elsewhere"})
    by_folder = add_collector_package("nova unrelated")
    pyload_core.api.set_package_data(by_folder, {"_folder": "Holiday-2026"})
    other = add_collector_package("nova taxes")

    html = user_client.get(COLLECTOR, query_string={"search": " HOLIDAY "}).get_data(as_text=True)

    listed = _listed_package_ids(html)
    assert by_name in listed
    assert by_folder in listed
    assert other not in listed
    total = len(pyload_core.api.get_collector())
    assert f"{len(listed)} / {total} packages match" in html


def test_search_without_a_match_says_so(user_client, package_id):
    html = user_client.get(COLLECTOR, query_string={"search": "no such package"}).get_data(as_text=True)

    assert _listed_package_ids(html) == []
    assert "No package matches the search" in html
    assert "No collected packages" not in html


def test_search_keeps_packages_open_that_it_hides(user_client, add_collector_package):
    shown = add_collector_package("nova shown")
    hidden = add_collector_package("nova hidden")

    html = user_client.get(
        COLLECTOR, query_string={"search": "shown", "expanded": [shown, hidden, 987654]}
    ).get_data(as_text=True)

    assert _listed_package_ids(html) == [shown]
    assert html.count(f'name="expanded" value="{shown}"') == 1
    assert html.count(f'name="expanded" value="{hidden}"') == 1
    assert "987654" not in html
    assert "nova hidden" not in html


def test_page_without_search_shows_no_match_count(user_client, package_id):
    html = user_client.get("/collector").get_data(as_text=True)

    assert 'id="package-search"' in html
    assert 'form="packages"' in html
    assert "packages match" not in html


@pytest.mark.parametrize(
    "path, destination", [("/queue", "queue"), ("/collector", "collector")]
)
def test_package_pages_use_nova(user_client, path, destination):
    response = user_client.get(path)
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "bootstrap" not in html.lower()
    assert f'hx-get="/fragments/packages/{destination}"' in html
    assert ("downloadsChanged from:body" in html) == (destination == "queue")
    assert 'hx-swap="morph:outerHTML"' in html
    assert "/web/_themes/nova/js/packages.js" in html
    assert '<dialog id="edit-package"' in html


def test_empty_queue_shows_empty_state(user_client, pyload_core, monkeypatch):
    monkeypatch.setattr(pyload_core.api, "get_queue", lambda: [])

    html = user_client.get("/fragments/packages/queue").get_data(as_text=True)

    assert html.lstrip().startswith('<form id="packages"')
    assert 'class="empty"' in html
    assert "data-select-all" not in html


def test_packages_are_listed_collapsed(user_client, package_id):
    html = user_client.get("/collector").get_data(as_text=True)

    assert f'id="package-{package_id}"' in html
    assert "nova &lt;package&gt;" in html
    assert 'aria-expanded="false"' in html
    assert f'name="selected" value="{package_id}"' in html
    assert 'name="expanded"' not in html
    assert 'class="link"' not in html


def test_toggle_expands_and_collapses_a_package(user_client, pyload_core, package_id):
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
    user_client, add_collector_package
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


def _download(fid, package_id, **changes):
    from pyload.core.datatypes.data import DownloadInfo
    from pyload.core.datatypes.enums import DownloadStatus

    values = {
        "fid": fid,
        "name": "s01e01.mkv",
        "speed": 2048,
        "eta": 2,
        "format_eta": "00:00:02",
        "bleft": 2048,
        "size": 4096,
        "format_size": "4.00 KiB",
        "percent": 50,
        "status": DownloadStatus.DOWNLOADING,
        "statusmsg": "downloading",
        "format_wait": "00:00:00",
        "wait_until": 0,
        "package_id": package_id,
        "package_name": "",
        "plugin": "",
        "info": "",
    }
    return DownloadInfo(**values | changes)


def _store_link(pyload_core, link_id, status, size):
    pyfile = pyload_core.files.get_file(link_id)
    pyfile.size = size
    pyfile.set_status(status)
    pyfile.release()


@pytest.mark.parametrize(
    "stored_sizes, bar, size, time_left",
    [
        (
            (1024, 4096, 2048),
            'max="7168" value="3072"',
            "3.00 KiB / 7.00 KiB",
            "00:00:02 left",
        ),
        (
            (1024, 0, 2048),
            'max="7168" value="3072"',
            "3.00 KiB / 7.00 KiB",
            "00:00:02 left",
        ),
        (
            (0, 4096, 2048),
            'max="6144" value="2048"',
            "2.00 KiB / 6.00 KiB",
            "00:00:02 left",
        ),
        ((1024, 4096, 0), 'max="3" value="1.5"', "3.00 KiB", None),
    ],
    ids=[
        "every size is stored",
        "size known to the download",
        "finished link without size",
        "open link without size",
    ],
)
def test_package_bar_counts_bytes_once_every_open_link_has_a_size(
    user_client,
    pyload_core,
    monkeypatch,
    package_id,
    stored_sizes,
    bar,
    size,
    time_left,
):
    finished, loading, failed = _link_ids(pyload_core, package_id)
    _store_link(pyload_core, finished, "finished", stored_sizes[0])
    _store_link(pyload_core, loading, "downloading", stored_sizes[1])
    _store_link(pyload_core, failed, "failed", stored_sizes[2])
    monkeypatch.setattr(
        pyload_core.api, "status_downloads", lambda: [_download(loading, package_id)]
    )

    html = user_client.get(COLLECTOR).get_data(as_text=True)

    assert f'<progress class="package-progress" {bar}' in html
    assert f'<span class="package-size">{size}</span>' in html
    assert "2.00 KiB/s" in html
    assert ("left" in html) == bool(time_left)
    if time_left:
        assert time_left in html


def test_link_in_work_shows_its_progress(
    user_client, pyload_core, monkeypatch, add_collector_package
):
    from pyload.core.datatypes.enums import DownloadStatus

    package_id = add_collector_package(
        links=[*PACKAGE_LINKS, "http://localhost/nova-d.bin"]
    )
    loading, waiting, processing, queued = _link_ids(pyload_core, package_id)
    downloads = [
        _download(loading, package_id, percent=25, format_eta="00:00:07"),
        _download(
            waiting,
            package_id,
            percent=0,
            speed=0,
            status=DownloadStatus.WAITING,
            format_wait="00:01:30",
            format_size="8.00 KiB",
        ),
        _download(
            processing,
            package_id,
            percent=80,
            speed=0,
            status=DownloadStatus.PROCESSING,
        ),
    ]
    monkeypatch.setattr(pyload_core.api, "status_downloads", lambda: downloads)

    html = user_client.get(COLLECTOR, query_string={"expanded": package_id}).get_data(
        as_text=True
    )
    rows = {
        int(link_id): row
        for link_id, row in re.findall(r'<li id="file-(\d+)"(.*?)</li>', html, re.S)
    }

    assert '<progress class="download-progress" max="100" value="25"' in rows[loading]
    assert "2.00 KiB/s" in rows[loading]
    assert "00:00:07 left" in rows[loading]
    assert "Waiting: 00:01:30" in rows[waiting]
    assert "KiB/s" not in rows[waiting]
    assert "8.00 KiB &middot;" in rows[waiting]
    assert (
        '<progress class="download-progress" max="100" value="80"' in rows[processing]
    )
    assert "B/s" not in rows[processing]
    assert "<progress" not in rows[queued]


def _package_chips(html):
    return {
        int(package_id): re.findall(r'class="badge badge-(\w+)">([^<]*)<', row)
        for package_id, row in re.findall(
            r'<li id="package-(\d+)"(.*?)</li>', html, re.S
        )
    }


def _store_links(pyload_core, package_id, *statuses):
    for link_id, status in zip(_link_ids(pyload_core, package_id), statuses):
        _store_link(pyload_core, link_id, status, 0)


def test_package_row_names_the_states_of_its_links(
    user_client, pyload_core, add_collector_package
):
    mixed = add_collector_package("nova mixed")
    _store_links(pyload_core, mixed, "failed", "downloading", "aborted")
    done = add_collector_package("nova done")
    _store_links(pyload_core, done, "finished", "finished", "skipped")
    untouched = add_collector_package("nova untouched")
    checked = add_collector_package(
        "nova checked", [f"http://localhost/checked-{number}.bin" for number in range(4)]
    )
    _store_links(pyload_core, checked, "online", "offline", "unknown")

    chips = _package_chips(user_client.get(COLLECTOR).get_data(as_text=True))
    pyload_core.api.move_packages(1, [untouched, checked])
    queued_chips = _package_chips(user_client.get(QUEUE).get_data(as_text=True))

    assert chips[mixed] == [
        ("active", "1 downloading"),
        ("danger", "1 failed"),
        ("idle", "1 stopped"),
    ]
    assert chips[done] == [("ok", "2 finished")]
    assert chips[untouched] == [("idle", "3 unknown")]
    assert chips[checked] == [
        ("ok", "1 online"),
        ("danger", "1 offline"),
        ("idle", "2 unknown"),
    ]
    assert queued_chips[untouched] == []
    assert queued_chips[checked] == [("danger", "1 offline")]


def _links_in_order(pyload_core, package_id):
    links = pyload_core.api.get_package_data(package_id).links
    return [
        (link.url.rsplit("/", 1)[1], link.order)
        for link in sorted(links, key=lambda link: link.order)
    ]


def test_move_online_links_only_puts_them_into_a_queued_package_of_the_same_kind(
    user_client, pyload_core, add_collector_package
):
    collected = add_collector_package(
        "nova <half>", [f"http://localhost/{letter}.bin" for letter in "abcde"]
    )
    _store_links(pyload_core, collected, "offline", "online", "queued", "online")
    pyload_core.api.set_package_data(collected, {"password": "secret"})

    response = user_client.post(f"{COLLECTOR}/{collected}/move-online")

    queued, still_collected = _packages_named(pyload_core, "nova <half>")
    moved = pyload_core.api.get_package_data(queued.pid)
    left = pyload_core.api.get_package_data(collected)
    in_queue = _links_in_order(pyload_core, queued.pid)
    pyload_core.files.delete_package(queued.pid)
    assert in_queue == [("b.bin", 0), ("d.bin", 1)]
    assert still_collected.pid == collected
    assert _links_in_order(pyload_core, collected) == [
        ("a.bin", 0),
        ("c.bin", 1),
        ("e.bin", 2),
    ]
    assert (moved.dest, moved.folder, moved.password) == (1, left.folder, "secret")
    message = json.loads(response.headers["HX-Trigger"])["showToast"]["message"]
    assert message == "Online links moved to Downloads"


@pytest.mark.parametrize(
    "statuses, offered, queued, collected",
    [
        (("online", "offline", "queued"), True, 1, 1),
        (("online", "online", "online"), False, 1, 0),
        (("offline", "queued", "unknown"), False, 0, 1),
    ],
)
def test_move_online_links_only_is_offered_where_it_leaves_links_behind(
    user_client,
    pyload_core,
    add_collector_package,
    monkeypatch,
    statuses,
    offered,
    queued,
    collected,
):
    package_id = add_collector_package("nova partly")
    _store_links(pyload_core, package_id, *statuses)
    add_package = Mock(wraps=pyload_core.files.add_package)
    monkeypatch.setattr(pyload_core.files, "add_package", add_package)

    html = user_client.get(COLLECTOR, query_string={"expanded": package_id}).get_data(
        as_text=True
    )
    user_client.post(f"{COLLECTOR}/{package_id}/move-online")

    in_queue = [
        package.pid
        for package in pyload_core.api.get_queue()
        if package.name == "nova partly"
    ]
    in_collector = [
        package.pid
        for package in pyload_core.api.get_collector()
        if package.name == "nova partly"
    ]
    for added in set(in_queue) - {package_id}:
        pyload_core.files.delete_package(added)
    assert (f'id="package-move-online-{package_id}"' in html) is offered
    assert (len(in_queue), len(in_collector)) == (queued, collected)
    assert add_package.call_count == offered


def test_move_online_links_only_is_not_offered_in_the_queue(
    user_client, pyload_core, add_collector_package
):
    package_id = add_collector_package("nova partly")
    _store_links(pyload_core, package_id, "online", "offline")
    pyload_core.api.move_packages(1, [package_id])

    html = user_client.get(QUEUE, query_string={"expanded": package_id}).get_data(
        as_text=True
    )

    assert f'id="package-details-{package_id}"' in html
    assert "package-move-online" not in html


@pytest.fixture
def packages_by_state(pyload_core, add_collector_package):
    packages = {
        state: add_collector_package(f"nova {state}")
        for state in ("active", "failed", "stopped", "finished", "untouched")
    }
    _store_links(pyload_core, packages["active"], "waiting")
    _store_links(pyload_core, packages["failed"], "offline")
    _store_links(pyload_core, packages["stopped"], "aborted")
    _store_links(pyload_core, packages["finished"], "finished", "skipped", "finished")
    return packages


@pytest.mark.parametrize(
    "state, listed",
    [
        ("active", ["active"]),
        ("failed", ["failed"]),
        ("stopped", ["stopped"]),
        ("finished", ["finished"]),
        ("", ["active", "failed", "stopped", "finished", "untouched"]),
        ("no such state", ["active", "failed", "stopped", "finished", "untouched"]),
    ],
)
def test_state_filter_lists_the_packages_in_that_state(
    user_client, packages_by_state, state, listed
):
    html = user_client.get(COLLECTOR, query_string={"state": state}).get_data(
        as_text=True
    )

    assert _listed_package_ids(html) == [packages_by_state[name] for name in listed]
    checked = state if state in listed else ""
    assert f'name="state" value="{checked}" autocomplete="off" checked' in html
    assert len(re.findall(r'name="state"[^>]* checked', html)) == 1


def test_state_filter_counts_the_packages_of_each_state(user_client, packages_by_state):
    html = user_client.get(COLLECTOR, query_string={"state": "failed"}).get_data(
        as_text=True
    )

    counts = re.findall(r'(\w+) <span class="chip-count">(\d+)</span>', html)

    assert counts == [
        ("All", "5"),
        ("Active", "1"),
        ("Failed", "1"),
        ("Stopped", "1"),
        ("Finished", "1"),
    ]


def test_state_without_a_package_says_so_and_keeps_the_filter(user_client, package_id):
    html = user_client.get(COLLECTOR, query_string={"state": "failed"}).get_data(
        as_text=True
    )

    assert _listed_package_ids(html) == []
    assert "No package is in this state" in html
    assert "No collected packages" not in html
    assert 'id="state-filter"' in html


def test_empty_list_says_that_it_is_empty_whatever_state_is_asked_for(
    user_client, pyload_core, monkeypatch
):
    monkeypatch.setattr(pyload_core.api, "get_queue", lambda: [])

    html = user_client.get(QUEUE, query_string={"state": "failed"}).get_data(as_text=True)

    assert "No packages to download" in html
    assert "No package is in this state" not in html


def test_page_reads_the_list_state_from_its_address(user_client, packages_by_state):
    failed = packages_by_state["failed"]

    html = user_client.get(
        "/collector", query_string={"state": "failed", "search": "nova", "expanded": failed}
    ).get_data(as_text=True)

    assert _listed_package_ids(html) == [failed]
    assert f'id="package-details-{failed}"' in html
    assert 'id="package-search"' in html
    assert 'value="nova"' in html


def _chosen_sort(html):
    return re.search(
        r'<select id="package-sort".*?<option value="([^"]*)" selected>', html, re.S
    )[1]


@pytest.mark.parametrize(
    "sort, chosen, order",
    [
        ("name", "name", [2, 1, 0]),
        ("-size", "-size", [1, 0, 2]),
        ("-progress", "-progress", [2, 1, 0]),
        ("nonsense", "", [0, 1, 2]),
    ],
)
def test_list_is_sorted_by_name_size_or_progress(
    user_client, pyload_core, add_collector_package, sort, chosen, order
):
    untouched = add_collector_package(
        "nova part 10", ["http://localhost/ten-a.bin", "http://localhost/ten-b.bin"]
    )
    half = add_collector_package(
        "Nova Part 9", ["http://localhost/nine-a.bin", "http://localhost/nine-b.bin"]
    )
    done = add_collector_package("nova part 2", ["http://localhost/two.bin"])
    for link_id in _link_ids(pyload_core, untouched):
        _store_link(pyload_core, link_id, "queued", 150)
    _store_link(pyload_core, _link_ids(pyload_core, half)[0], "finished", 400)
    _store_link(pyload_core, _link_ids(pyload_core, half)[1], "queued", 400)
    _store_link(pyload_core, _link_ids(pyload_core, done)[0], "finished", 300)
    packages = [untouched, half, done]

    html = user_client.get(COLLECTOR, query_string={"sort": sort}).get_data(
        as_text=True
    )

    listed = [pid for pid in _listed_package_ids(html) if pid in packages]
    assert listed == [packages[position] for position in order]
    assert _chosen_sort(html) == chosen


def test_sorted_list_offers_no_reordering_of_its_packages(
    user_client, add_collector_package
):
    package_id = add_collector_package("nova sorted")
    shown = {"expanded": package_id}

    by_hand = user_client.get(COLLECTOR, query_string=shown).get_data(as_text=True)
    by_name = user_client.get(
        COLLECTOR, query_string={**shown, "sort": "name"}
    ).get_data(as_text=True)

    assert "Move up: nova sorted" in by_hand
    assert "Move up: nova sorted" not in by_name
    assert "Move up: nova-a.bin" in by_name


def test_list_has_the_order_of_the_last_visit_and_the_other_list_its_own(
    user_client, pyload_core, add_collector_package
):
    second = add_collector_package("nova b")
    first = add_collector_package("nova a")
    queued = add_collector_package("nova queued")
    pyload_core.api.move_packages(1, [queued])

    user_client.get(COLLECTOR, query_string={"sort": "name"})
    next_visit = user_client.get("/collector").get_data(as_text=True)
    other_list = user_client.get("/queue").get_data(as_text=True)
    user_client.get(COLLECTOR, query_string={"sort": ""})
    visit_after_that = user_client.get("/collector").get_data(as_text=True)

    listed = [pid for pid in _listed_package_ids(next_visit) if pid in (first, second)]
    assert listed == [first, second]
    assert _chosen_sort(next_visit) == "name"
    assert _chosen_sort(other_list) == ""
    assert _chosen_sort(visit_after_that) == ""


@pytest.mark.parametrize(
    "action, method_name",
    [("restart", "restart_packages"), ("recheck", "recheck_packages")],
)
def test_package_action_calls_the_api(
    user_client, pyload_core, monkeypatch, package_id, action, method_name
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
    user_client, pyload_core, monkeypatch, add_collector_package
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


def test_bulk_action_without_selection_only_gives_a_hint(
    user_client, pyload_core, monkeypatch, add_collector_package
):
    add_collector_package("nova unselected")
    calls = _record_calls(monkeypatch, pyload_core.api, "delete_packages")

    response = user_client.post(f"{COLLECTOR}/delete")

    assert response.status_code == 200
    assert calls == []
    message = json.loads(response.headers["HX-Trigger"])["showToast"]["message"]
    assert message == "Select at least one package first."
    assert user_client.post(f"{COLLECTOR}/explode").status_code == 404


def test_move_package_to_queue(user_client, pyload_core, package_id):
    html = user_client.post(f"{COLLECTOR}/{package_id}/move").get_data(as_text=True)

    assert f'id="package-{package_id}"' not in html
    assert package_id not in _collector_ids(pyload_core)
    assert package_id in [package.pid for package in pyload_core.api.get_queue()]

    html = user_client.post(
        "/fragments/packages/queue/move", data={"selected": package_id}
    ).get_data(as_text=True)

    assert f'id="package-{package_id}"' not in html
    assert package_id in _collector_ids(pyload_core)


def test_delete_packages(user_client, pyload_core, add_collector_package):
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


def test_reorder_packages(user_client, pyload_core, add_collector_package):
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


@pytest.mark.parametrize("data", [{}, {"position": "-1"}])
def test_reorder_needs_a_position(user_client, package_id, data):
    response = user_client.post(f"{COLLECTOR}/{package_id}/order", data=data)

    assert response.status_code == 400


def test_reverse_links(user_client, pyload_core, package_id):
    before = _link_ids(pyload_core, package_id)

    response = user_client.post(f"{COLLECTOR}/{package_id}/reverse")

    assert response.status_code == 200
    assert _link_ids(pyload_core, package_id) == before[::-1]


def test_file_actions(user_client, pyload_core, monkeypatch, package_id):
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


def _link_status(pyload_core, link_id):
    return pyload_core.api.get_file_data(link_id).status


def _checked_links(html):
    return [
        int(link_id)
        for link_id in re.findall(r'name="selected_links" value="(\d+)"[^>]*checked', html)
    ]


def test_link_is_skipped_and_turned_on_again(user_client, pyload_core, package_id):
    first, second, _ = _link_ids(pyload_core, package_id)

    skipped = user_client.post(
        f"{COLLECTOR}/files/{first}/skip", data={"expanded": package_id}
    ).get_data(as_text=True)

    assert _link_status(pyload_core, first) == 4
    assert _link_status(pyload_core, second) != 4
    assert f'id="file-skip-{first}"' not in skipped
    assert f'id="file-unskip-{first}"' in skipped
    assert f'id="file-skip-{second}"' in skipped
    assert f'id="file-unskip-{second}"' not in skipped

    unskipped = user_client.post(
        f"{COLLECTOR}/files/{first}/unskip", data={"expanded": package_id}
    ).get_data(as_text=True)

    assert _link_status(pyload_core, first) == 3
    assert f'id="file-skip-{first}"' in unskipped


def test_skip_stops_an_active_link_first(user_client, pyload_core, package_id):
    link_id = _link_ids(pyload_core, package_id)[0]
    pyfile = pyload_core.files.get_file(link_id)
    pyfile.set_status("downloading")
    status_at_abort = []
    pyfile.abort_download = lambda: status_at_abort.append(pyfile.status)

    user_client.post(f"{COLLECTOR}/files/{link_id}/skip")
    pyfile.release()

    assert status_at_abort == [12]
    assert _link_status(pyload_core, link_id) == 4


def test_finished_link_is_not_skipped(user_client, pyload_core, package_id):
    link_id = _link_ids(pyload_core, package_id)[0]
    pyfile = pyload_core.files.get_file(link_id)
    pyfile.set_status("finished")
    pyfile.release()

    html = user_client.post(
        f"{COLLECTOR}/files/{link_id}/skip", data={"expanded": package_id}
    ).get_data(as_text=True)

    assert f'id="file-skip-{link_id}"' not in html
    assert _link_status(pyload_core, link_id) == 0


def test_selected_links_of_a_package_are_skipped_at_once(
    user_client, pyload_core, add_collector_package
):
    package_id = add_collector_package()
    other_package = add_collector_package("nova other")
    first, second, third = _link_ids(pyload_core, package_id)
    foreign = _link_ids(pyload_core, other_package)[0]

    response = user_client.post(
        f"{COLLECTOR}/{package_id}/links/skip",
        data={"expanded": package_id, "selected_links": [third, first, foreign]},
    )

    skipped = [
        _link_status(pyload_core, link_id) == 4
        for link_id in (first, second, third, foreign)
    ]
    assert skipped == [True, False, True, False]
    assert json.loads(response.headers["HX-Trigger"])["showToast"]["message"] == "Skipped"
    assert _checked_links(response.get_data(as_text=True)) == []


def test_links_selected_in_another_package_stay_selected(
    user_client, pyload_core, add_collector_package
):
    package_id = add_collector_package()
    other_package = add_collector_package("nova other")
    first = _link_ids(pyload_core, package_id)[0]
    foreign = _link_ids(pyload_core, other_package)[:2]

    response = user_client.post(
        f"{COLLECTOR}/{package_id}/links/skip",
        data={
            "expanded": [package_id, other_package],
            "selected_links": [first, *foreign],
        },
    )

    assert _checked_links(response.get_data(as_text=True)) == foreign


def test_selected_links_are_restarted_with_one_call(
    user_client, pyload_core, monkeypatch, package_id
):
    first, second, third = _link_ids(pyload_core, package_id)
    calls = _record_calls(monkeypatch, pyload_core.api, "restart_files")

    user_client.post(
        f"{COLLECTOR}/{package_id}/links/restart", data={"selected_links": [second, first]}
    )

    assert calls == [([first, second],)]


def test_selected_links_are_deleted_after_their_downloads_are_stopped(
    user_client, pyload_core, monkeypatch, package_id
):
    first, second, third = _link_ids(pyload_core, package_id)
    api = Mock()
    monkeypatch.setattr(pyload_core.api, "stop_downloads", api.stop_downloads)
    monkeypatch.setattr(pyload_core.api, "delete_files", api.delete_files)

    user_client.post(
        f"{COLLECTOR}/{package_id}/links/delete", data={"selected_links": [first, third]}
    )

    assert api.mock_calls == [
        call.stop_downloads([first, third]),
        call.delete_files([first, third]),
    ]


def test_link_action_without_selection_only_gives_a_hint(
    user_client, pyload_core, monkeypatch, package_id
):
    calls = _record_calls(monkeypatch, pyload_core.api, "skip_files")

    response = user_client.post(f"{COLLECTOR}/{package_id}/links/skip")

    toast = json.loads(response.headers["HX-Trigger"])["showToast"]
    assert toast["message"] == "Select at least one link first."
    assert calls == []
    assert user_client.post(f"{COLLECTOR}/{package_id}/links/explode").status_code == 404


def test_refresh_keeps_the_selected_links(user_client, pyload_core, package_id):
    first, second, third = _link_ids(pyload_core, package_id)

    some = user_client.get(
        COLLECTOR, query_string={"expanded": package_id, "selected_links": [second]}
    ).get_data(as_text=True)
    every = user_client.get(
        COLLECTOR,
        query_string={"expanded": package_id, "selected_links": [first, second, third]},
    ).get_data(as_text=True)

    assert _checked_links(some) == [second]
    assert not re.search(r"data-select-links\s+checked", some)
    assert _checked_links(every) == [first, second, third]
    assert re.search(r"data-select-links\s+checked", every)


def test_link_selection_needs_a_permission(list_only_client, pyload_core, package_id):
    client = list_only_client
    link_id = _link_ids(pyload_core, package_id)[0]

    html = client.get(COLLECTOR, query_string={"expanded": package_id}).get_data(
        as_text=True
    )
    skip_one = client.post(f"{COLLECTOR}/files/{link_id}/skip")
    skip_selected = client.post(
        f"{COLLECTOR}/{package_id}/links/skip", data={"selected_links": link_id}
    )

    assert f'id="file-{link_id}"' in html
    assert 'name="selected_links"' not in html
    assert "data-select-links" not in html
    assert f'id="file-skip-{link_id}"' not in html
    assert skip_one.status_code == 403
    assert skip_selected.status_code == 403
    assert _link_status(pyload_core, link_id) != 4


def test_delete_stops_the_download_of_a_link_first(
    user_client, pyload_core, monkeypatch, package_id
):
    link_id = _link_ids(pyload_core, package_id)[0]
    api = Mock()
    monkeypatch.setattr(pyload_core.api, "stop_downloads", api.stop_downloads)
    monkeypatch.setattr(pyload_core.api, "delete_files", api.delete_files)

    user_client.post(f"{COLLECTOR}/files/{link_id}/delete")

    assert api.mock_calls == [call.stop_downloads([link_id]), call.delete_files([link_id])]


def test_delete_stops_the_downloads_of_the_packages_first(
    user_client, pyload_core, monkeypatch, package_id
):
    downloads = [_download(7, package_id), _download(8, package_id + 1)]
    api = Mock()
    monkeypatch.setattr(pyload_core.api, "status_downloads", lambda: downloads)
    monkeypatch.setattr(pyload_core.api, "stop_downloads", api.stop_downloads)
    monkeypatch.setattr(pyload_core.api, "delete_packages", api.delete_packages)

    user_client.post(f"{COLLECTOR}/{package_id}/delete")

    assert api.mock_calls == [call.stop_downloads([7]), call.delete_packages([package_id])]


@pytest.mark.parametrize(
    "action, method_name",
    [("delete-finished", "delete_finished"), ("restart-failed", "restart_failed")],
)
def test_list_actions_call_the_api(
    user_client, pyload_core, monkeypatch, action, method_name
):
    calls = _record_calls(monkeypatch, pyload_core.api, method_name)

    response = user_client.post(f"{COLLECTOR}/{action}")

    assert response.status_code == 200
    assert calls == [()]
    assert "showToast" in json.loads(response.headers["HX-Trigger"])


@pytest.mark.parametrize("destination, left", [("collector", (1, 3)), ("queue", (3, 2))])
def test_delete_offline_removes_the_offline_links_of_that_list_only(
    user_client, pyload_core, add_collector_package, destination, left
):
    from pyload.core.datatypes.enums import Destination

    collected = add_collector_package("nova collected")
    _store_links(pyload_core, collected, "offline", "online", "offline")
    queued = add_collector_package("nova queued")
    _store_links(pyload_core, queued, "offline", "queued", "temp. offline")
    pyload_core.api.move_packages(Destination.QUEUE, [queued])

    response = user_client.post(f"/fragments/packages/{destination}/delete-offline")

    message = json.loads(response.headers["HX-Trigger"])["showToast"]["message"]
    assert message == "Offline links deleted"
    assert (
        len(_link_ids(pyload_core, collected)),
        len(_link_ids(pyload_core, queued)),
    ) == left


@pytest.mark.parametrize(
    "link_counts, question",
    [
        ([(0, 1, 2), (0, 2, 1)], "Delete the 2 offline links of this list?"),
        ([(0, 6, 1), (0, 8, 1), (0, 2, 1)], None),
    ],
)
def test_delete_offline_is_offered_while_the_list_has_offline_links(
    user_client, list_only_client, pyload_core, monkeypatch, package_id, link_counts, question
):
    monkeypatch.setattr(
        pyload_core.db,
        "get_link_status_counts",
        lambda: [(package_id, status, count) for _, status, count in link_counts],
    )

    html = user_client.get(COLLECTOR).get_data(as_text=True)
    without_permission = list_only_client.get(COLLECTOR).get_data(as_text=True)

    assert re.findall(r'id="delete-offline".*?hx-confirm="([^"]+)"', html, re.S) == (
        [question] if question else []
    )
    assert 'id="delete-offline"' not in without_permission
    assert list_only_client.post(f"{COLLECTOR}/delete-offline").status_code == 403


def test_edit_package(user_client, pyload_core, package_id):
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
        path, data={"name": "nova renamed", "folder": "new_folder", "password": "pw"}
    )
    events = json.loads(response.headers["HX-Trigger"])
    assert events["closeDialog"] == {"id": "edit-package"}
    assert events["packagesChanged"] is True
    package = pyload_core.api.get_package_info(package_id)
    assert package.name == "nova renamed"
    assert package.folder == "new_folder"
    assert package.password == "pw"


def test_edit_package_shows_the_folder_as_it_was_stored(user_client, pyload_core, package_id):
    response = user_client.post(
        f"/fragments/packages/{package_id}/edit",
        data={"name": "nova renamed", "folder": "new/folder", "password": ""},
    )
    html = response.get_data(as_text=True)

    assert json.loads(response.headers["HX-Trigger"]) == {"packagesChanged": True}
    assert 'class="notice notice-error"' in html
    assert 'value="new_folder"' in html
    assert pyload_core.api.get_package_info(package_id).name == "nova renamed"


def test_extract_is_hidden_without_the_addon(user_client, pyload_core, package_id):
    pyload_core.api.move_packages(1, [package_id])

    html = user_client.get(QUEUE, query_string={"toggle": package_id}).get_data(
        as_text=True
    )

    assert f'id="package-delete-{package_id}"' in html
    assert f'id="package-extract-{package_id}"' not in html
    assert user_client.post(f"{QUEUE}/{package_id}/extract").status_code == 404


def test_move_to_library_is_hidden_without_the_addon(
    user_client, pyload_core, package_id
):
    pyload_core.api.move_packages(1, [package_id])

    html = user_client.get(QUEUE, query_string={"toggle": package_id}).get_data(
        as_text=True
    )

    assert f'id="package-delete-{package_id}"' in html
    assert f'id="package-library-{package_id}"' not in html
    assert user_client.post(f"{QUEUE}/{package_id}/library").status_code == 404


def test_link_grabber_offers_restart_only_for_a_link_that_went_wrong_and_no_stop(
    user_client, pyload_core, monkeypatch, add_collector_package
):
    for addon, method in [
        ("ExtractArchive", "extract_package"),
        ("MediaLibrary", "move_package"),
    ]:
        monkeypatch.setitem(pyload_core.addon_manager.rpc_methods, addon, {method: ""})
    package_id = add_collector_package("nova collected")
    queued, failed, aborted = _link_ids(pyload_core, package_id)
    _store_links(pyload_core, package_id, "queued", "failed", "aborted")
    shown = {"expanded": package_id}

    def offered(html):
        return re.findall(
            r'id="((?:(?:bulk|links|package|file)-)?'
            r'(?:restart|stop|resume|extract|library)[-\w]*)"',
            html,
        )

    collected = user_client.get(COLLECTOR, query_string=shown).get_data(as_text=True)
    pyload_core.api.move_packages(1, [package_id])
    downloads = user_client.get(QUEUE, query_string=shown).get_data(as_text=True)

    assert offered(collected) == [
        "resume-stopped",
        "restart-failed",
        f"package-resume-{package_id}",
        f"file-restart-{failed}",
        f"file-resume-{aborted}",
    ]
    assert offered(downloads) == [
        "bulk-restart",
        "resume-stopped",
        "restart-failed",
        f"package-stop-{package_id}",
        f"package-resume-{package_id}",
        f"package-restart-{package_id}",
        f"package-extract-{package_id}",
        f"package-library-{package_id}",
        f"links-restart-{package_id}",
        f"file-stop-{queued}",
        f"file-restart-{queued}",
        f"file-restart-{failed}",
        f"file-resume-{aborted}",
    ]


def test_list_without_a_link_to_stop_or_to_resume_offers_neither(
    user_client, pyload_core, add_collector_package
):
    package_id = add_collector_package("nova done")
    _store_links(pyload_core, package_id, "finished", "failed", "processing")
    pyload_core.api.move_packages(1, [package_id])

    html = user_client.get(QUEUE, query_string={"expanded": package_id}).get_data(
        as_text=True
    )

    assert f'id="package-details-{package_id}"' in html
    assert re.findall(r'id="[\w-]*(?:stop|resume)[\w-]*"', html) == []


def test_package_is_stopped_and_resumed_without_its_finished_and_failed_links(
    user_client, pyload_core, add_collector_package
):
    package_id = add_collector_package("nova held")
    other_id = add_collector_package("nova other")
    _store_links(pyload_core, package_id, "queued", "finished", "failed")
    pyload_core.api.move_packages(1, [package_id, other_id])
    links = _link_ids(pyload_core, package_id) + _link_ids(pyload_core, other_id)[:1]

    def statuses():
        return [_link_status(pyload_core, link_id) for link_id in links]

    user_client.post(f"{QUEUE}/{package_id}/stop")
    after_stop = statuses()
    _store_link(pyload_core, links[-1], "aborted", 0)
    user_client.post(f"{QUEUE}/{package_id}/resume")

    assert after_stop == [9, 0, 8, 3]
    assert statuses() == [3, 0, 8, 9]


def test_link_is_stopped_alone(user_client, pyload_core, add_collector_package):
    package_id = add_collector_package("nova held")
    pyload_core.api.move_packages(1, [package_id])
    first, second, _ = _link_ids(pyload_core, package_id)

    user_client.post(f"{QUEUE}/files/{first}/stop")

    assert [_link_status(pyload_core, link_id) for link_id in (first, second)] == [9, 3]


def test_resume_stopped_resumes_the_stopped_links_of_its_list_only(
    user_client, pyload_core, add_collector_package
):
    queued_id = add_collector_package("nova queued")
    collected_id = add_collector_package("nova collected")
    _store_links(pyload_core, queued_id, "aborted", "failed")
    _store_links(pyload_core, collected_id, "aborted")
    pyload_core.api.move_packages(1, [queued_id])
    links = _link_ids(pyload_core, queued_id)[:2] + _link_ids(pyload_core, collected_id)[:1]

    user_client.post(f"{QUEUE}/resume-stopped")

    assert [_link_status(pyload_core, link_id) for link_id in links] == [3, 8, 9]


def test_move_to_library_calls_the_addon(user_client, pyload_core, monkeypatch, package_id):
    monkeypatch.setitem(
        pyload_core.addon_manager.rpc_methods, "MediaLibrary", {"move_package": ""}
    )
    calls = _record_calls(monkeypatch, pyload_core.api, "service_call")

    response = user_client.post(f"{COLLECTOR}/{package_id}/library")

    assert calls == [("MediaLibrary.move_package", [package_id])]
    toast = json.loads(response.headers["HX-Trigger"])["showToast"]
    assert toast["message"] == "Move to the library started"


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/fragments/packages/elsewhere"),
        ("post", "/fragments/packages/collector/1/explode"),
        ("post", "/fragments/packages/collector/files/1/explode"),
        ("get", "/fragments/packages/987654/edit"),
    ],
)
def test_unknown_package_routes_are_not_found(user_client, method, path):
    assert getattr(user_client, method)(path).status_code == 404


def test_package_actions_require_their_permission(list_only_client, package_id):
    client = list_only_client

    html = client.get(COLLECTOR, query_string={"toggle": package_id}).get_data(
        as_text=True
    )
    assert f'id="package-toggle-{package_id}"' in html
    assert 'class="link"' in html
    assert "hx-post" not in html
    assert "popovertarget" not in html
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


def test_layout_contains_captcha_dialog(user_client):
    html = user_client.get("/dashboard").get_data(as_text=True)

    assert '<dialog id="captcha"' in html
    assert "/web/_themes/nova/js/captcha.js" in html
    assert 'id="captcha-waiting"' not in html


def test_status_bar_offers_waiting_captcha(user_client, add_captcha):
    add_captcha()

    html = user_client.get("/fragments/status").get_data(as_text=True)

    assert 'id="captcha-waiting"' in html
    assert 'hx-get="/fragments/captcha"' in html
    assert 'hx-target="#captcha"' in html


def test_textual_captcha(user_client, pyload_core, add_captcha):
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


def test_positional_captcha(user_client, add_captcha):
    task = add_captcha("positional")

    html = user_client.get("/fragments/captcha").get_data(as_text=True)
    assert "data-captcha-position" in html
    assert 'type="submit"' not in html

    user_client.post("/fragments/captcha", data={"task_id": task.id, "result": "12,34"})

    assert task.result == (12, 34)


@pytest.mark.parametrize("result_type", ["interactive", "invisible"])
def test_browser_captcha(user_client, add_captcha, result_type):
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


@pytest.mark.parametrize("url", ["javascript:alert(1)", "//hoster.example/x"])
def test_browser_captcha_only_frames_http_urls(user_client, add_captcha, url):
    add_captcha("interactive", url=url)

    html = user_client.get("/fragments/captcha").get_data(as_text=True)

    assert "<iframe" not in html
    assert 'class="captcha-note"' in html


def test_captcha_without_task_closes_dialog(user_client):
    response = user_client.get("/fragments/captcha")

    assert response.get_data(as_text=True) == ""
    assert json.loads(response.headers["HX-Trigger"]) == {
        "closeDialog": {"id": "captcha"}
    }


def test_captcha_poll(user_client, pyload_core, add_captcha):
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


def test_next_captcha_follows_a_solved_one(user_client, add_captcha):
    first = add_captcha()
    second = add_captcha("positional")

    response = user_client.post(
        "/fragments/captcha", data={"task_id": first.id, "result": "abc"}
    )

    assert first.result == "abc"
    assert _after_settle(response) == {"openDialog": {"id": "captcha"}}
    assert f'name="task_id" value="{second.id}"' in response.get_data(as_text=True)


def test_empty_captcha_result_is_not_submitted(user_client, add_captcha):
    task = add_captcha()

    response = user_client.post(
        "/fragments/captcha", data={"task_id": task.id, "result": "  "}
    )

    assert task.result is None
    assert f'name="task_id" value="{task.id}"' in response.get_data(as_text=True)
    assert (
        user_client.post("/fragments/captcha", data={"result": "x"}).status_code == 400
    )


def test_captcha_needs_status_permission(list_only_client, add_captcha):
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
