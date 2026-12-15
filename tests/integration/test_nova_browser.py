"""
Tests of the theme's JavaScript, run in a real browser against a live server.

They need Google Chrome; `--browser-channel=chrome` in `pyproject.toml` makes Playwright
use the installed one instead of a download of its own.
"""

import base64
import os
import re
import struct
import threading
import time
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import expect
from werkzeug.serving import make_server

from pyload.core.datatypes.data import OnlineCheck, OnlineStatus
from pyload.core.datatypes.enums import Destination
from pyload.webui.app.blueprints import fragments_blueprint

BROWSER_TIME_ZONE = "Pacific/Kiritimati"
TOAST_LIFETIME_MS = 5000
OFFLINE_RETRY_MS = 5000
STATUS_POLL_MS = 2000
ADMIN = {"username": "nova_browser", "password": "nova_browser_password"}

ACTIVATE = "pyloadActivateInteractive"
ACTIVATED = "pyloadActivatedInteractive"
IFRAME_SIZE = "pyloadIframeSize"
SUBMIT_RESPONSE = "pyloadSubmitResponse"

CAPTCHA_FRAME_PATH = "/captcha-frame-stub"
CAPTCHA_FRAME = f"""<!DOCTYPE html>
<title>captcha frame</title>
<script>
  window.addEventListener("message", (event) => {{
    const message = JSON.parse(event.data);
    if (message.actionCode !== "{ACTIVATE}") {{
      return;
    }}
    window.receivedParams = message.params;
    const reply = (actionCode, params) =>
      event.source.postMessage(JSON.stringify({{ actionCode, params }}), "*");
    reply("{ACTIVATED}", {{}});
    reply("{IFRAME_SIZE}", {{ rect: {{ left: 10, top: 20, right: 310, bottom: 120 }} }});
  }});
</script>
"""


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    #: Playwright does not route what a service worker requests
    return {**browser_context_args, "timezone_id": BROWSER_TIME_ZONE, "service_workers": "block"}


@pytest.fixture(scope="module")
def live_server(app):
    csrf_was_enabled = app.config.get("WTF_CSRF_ENABLED", True)
    app.config["WTF_CSRF_ENABLED"] = True
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()
    app.config["WTF_CSRF_ENABLED"] = csrf_was_enabled


@pytest.fixture
def admin(app, pyload_core):
    with app.app_context():
        pyload_core.api.add_user(ADMIN["username"], ADMIN["password"])
        users = pyload_core.api.get_all_userdata().values()
    yield next(user for user in users if user.name == ADMIN["username"])
    with app.app_context():
        pyload_core.api.remove_user(ADMIN["username"])


@pytest.fixture
def change_stream(page):
    """Lets the pages of a test follow the stream of changes, which looks for them more often."""
    interval = fragments_blueprint.CHANGE_CHECK_SECONDS
    fragments_blueprint.CHANGE_CHECK_SECONDS = 0.05
    yield
    try:
        page.goto("about:blank")
        wait_until(
            lambda: fragments_blueprint.free_change_streams._value
            == fragments_blueprint.MAX_CHANGE_STREAMS
        )
    finally:
        fragments_blueprint.CHANGE_CHECK_SECONDS = interval


@pytest.fixture(autouse=True)
def pages_poll_unless_the_test_asks_for_the_change_stream(request, page):
    if "change_stream" not in request.fixturenames:
        page.route("**/fragments/events", lambda route: route.abort())


def sign_in(page, live_server):
    page.goto(f"{live_server}/login")
    page.fill("#username", ADMIN["username"])
    page.fill("#password", ADMIN["password"])
    page.click("#login button[type='submit']")
    expect(page).to_have_url(f"{live_server}/dashboard")
    #: A clock that is moved before the scripts of the page ran fires none of their timers
    page.wait_for_load_state()


@pytest.fixture
def signed_in_page(page, live_server, admin):
    sign_in(page, live_server)
    return page


@pytest.fixture
def add_collector_package(pyload_core):
    package_ids = []

    def add(name):
        links = [f"http://localhost/{name}-{letter}.bin" for letter in "abc"]
        package_ids.append(pyload_core.api.add_package(name, links, Destination.COLLECTOR))
        return package_ids[-1]

    yield add
    pyload_core.api.delete_packages(package_ids)


@pytest.fixture
def add_captcha(pyload_core):
    manager = pyload_core.captcha_manager
    tasks = []

    def add(result_type="textual", **params):
        params = {"plugin": "NovaHoster", "src": png_data_uri(200, 100), **params}
        task = manager.new_task("png", params, result_type)
        task.set_waiting(60)
        manager.tasks.append(task)
        tasks.append(task)
        return task

    yield add
    for task in tasks:
        manager.remove_task(task)


@pytest.fixture
def page_with_captcha(page, live_server, admin, add_captcha):
    """Signs in after the captcha exists, so the page shows it without waiting for a poll."""

    def open_page(result_type="textual", **params):
        task = add_captcha(result_type, **params)
        sign_in(page, live_server)
        return page, task

    return open_page


def serve_captcha_frame(page):
    page.route(
        f"**{CAPTCHA_FRAME_PATH}",
        lambda route: route.fulfill(content_type="text/html", body=CAPTCHA_FRAME),
    )


def png_data_uri(width, height):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    grayscale_header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    grey_rows = (b"\x00" + b"\x80" * width) * height
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", grayscale_header)
        + chunk(b"IDAT", zlib.compress(grey_rows))
        + chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png).decode()


def wait_until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition was not met in time"
        time.sleep(0.05)


def toast(page, text):
    return page.locator("#toasts .toast", has_text=text)


def skip_to_next_status_poll(page):
    """Needs `page.clock.install()` before the page was opened."""
    page.clock.fast_forward(STATUS_POLL_MS)


def collector_order(pyload_core, package_ids):
    packages = sorted(pyload_core.api.get_collector(), key=lambda package: package.order)
    return [package.pid for package in packages if package.pid in package_ids]


# app.js


def test_toast_disappears_after_its_lifetime(page, live_server, admin):
    page.clock.install()
    sign_in(page, live_server)
    flashed = toast(page, "Logged in successfully")
    expect(flashed).to_be_visible()

    page.clock.fast_forward(TOAST_LIFETIME_MS)

    expect(flashed).to_have_count(0, timeout=1000)


def test_htmx_posts_carry_the_csrf_token(signed_in_page, pyload_core):
    page = signed_in_page
    toggle = page.locator("#toggle-proxy")
    was_pressed = toggle.get_attribute("aria-pressed")
    page.click("#status-more")
    now_pressed = "false" if was_pressed == "true" else "true"
    try:
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", now_pressed)

        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", was_pressed)
    finally:
        if str(pyload_core.api.status_server().proxy).lower() != was_pressed:
            pyload_core.api.toggle_proxy()

    expect(page.locator("#toasts .toast-error")).to_have_count(0)


def test_csrf_token_of_a_response_is_sent_with_the_next_request(signed_in_page, pyload_core):
    page = signed_in_page
    sent_tokens = []

    def rotate_token_then_swallow(route):
        sent_tokens.append(route.request.headers.get("x-csrftoken"))
        if len(sent_tokens) == 1:
            response = route.fetch()
            route.fulfill(
                response=response, headers={**response.headers, "X-CSRFToken": "rotated token"}
            )
        else:
            route.fulfill(status=204)

    page.route("**/fragments/server/toggle-proxy", rotate_token_then_swallow)
    toggle = page.locator("#toggle-proxy")
    was_pressed = toggle.get_attribute("aria-pressed")
    page.click("#status-more")
    try:
        toggle.click()
        expect(toggle).not_to_have_attribute("aria-pressed", was_pressed)

        toggle.click()
        wait_until(lambda: len(sent_tokens) == 2)
    finally:
        if str(pyload_core.api.status_server().proxy).lower() != was_pressed:
            pyload_core.api.toggle_proxy()

    assert sent_tokens[0] != "rotated token"
    assert sent_tokens[1] == "rotated token"


def test_failed_request_shows_an_error_toast(signed_in_page):
    page = signed_in_page
    page.route(
        "**/fragments/server/toggle-proxy", lambda route: route.fulfill(status=500, body="broken")
    )

    page.click("#status-more")
    page.click("#toggle-proxy")

    expect(page.locator("#toasts .toast-error")).to_contain_text("500")


def test_repeated_message_is_shown_as_one_toast(signed_in_page):
    page = signed_in_page
    page.route(
        "**/fragments/server/toggle-proxy", lambda route: route.fulfill(status=500, body="broken")
    )
    page.evaluate(
        """() => {
            window.reportedErrors = 0;
            document.body.addEventListener("htmx:responseError", () => window.reportedErrors++);
        }"""
    )

    page.click("#status-more")
    page.click("#toggle-proxy")
    page.wait_for_function("window.reportedErrors === 1")
    page.click("#toggle-proxy")
    page.wait_for_function("window.reportedErrors === 2")

    expect(page.locator("#toasts .toast-error")).to_have_count(1)


def test_unreachable_server_shows_the_offline_toast(signed_in_page):
    page = signed_in_page
    page.route("**/fragments/server/toggle-proxy", lambda route: route.abort())

    page.click("#status-more")
    page.click("#toggle-proxy")

    expect(page.locator("#toasts .toast-error")).to_have_text("Server not reachable")


def test_submit_button_has_the_focus_again_after_its_request(signed_in_page):
    page = signed_in_page
    page.click("[data-open-dialog='add-package']")
    submit = page.locator("#add-package-submit")

    submit.focus()
    page.keyboard.press("Enter")

    expect(page.locator("#add-package-form .notice-error").first).to_be_visible()
    expect(submit).to_be_enabled()
    expect(submit).to_be_focused()


# captcha.js


def test_new_captcha_marks_the_tab_title_and_shows_a_toast(
    page, live_server, admin, pyload_core, add_captcha
):
    page.clock.install()
    sign_in(page, live_server)
    expect(page).to_have_title("Dashboard - pyLoadarr")

    task = add_captcha()
    skip_to_next_status_poll(page)

    expect(page).to_have_title("(!) Dashboard - pyLoadarr", timeout=1000)
    expect(toast(page, "New Captcha Request")).to_be_visible()

    pyload_core.captcha_manager.remove_task(task)
    skip_to_next_status_poll(page)

    expect(page).to_have_title("Dashboard - pyLoadarr", timeout=1000)


def test_waiting_captcha_marks_the_tab_title_on_load(page, live_server, admin, add_captcha):
    add_captcha()

    sign_in(page, live_server)

    expect(page).to_have_title("(!) Dashboard - pyLoadarr")
    expect(toast(page, "New Captcha Request")).to_have_count(0)


def test_waiting_captcha_puts_a_badge_on_the_tab_icon(
    page, live_server, admin, pyload_core, add_captcha
):
    page.clock.install()
    task = add_captcha()
    sign_in(page, live_server)
    tab_icon = page.locator('link[rel="icon"]')

    expect(tab_icon).to_have_attribute("href", re.compile("^data:image/png"))

    pyload_core.captcha_manager.remove_task(task)
    skip_to_next_status_poll(page)

    expect(tab_icon).to_have_attribute("href", re.compile(r"favicon\.ico$"), timeout=1000)


def test_textual_captcha_is_solved_in_the_dialog(page_with_captcha):
    page, task = page_with_captcha()
    dialog = page.locator("#captcha")

    page.click("#captcha-waiting")
    expect(dialog).to_have_attribute("open", "")
    expect(dialog.locator("#captcha-result")).to_be_focused()
    dialog.locator("#captcha-result").fill("nova text")
    dialog.locator("button[type='submit']").click()

    expect(dialog).not_to_have_attribute("open", "")
    assert task.result == "nova text"


def test_closed_captcha_dialog_is_emptied(page_with_captcha):
    page, _ = page_with_captcha()
    dialog = page.locator("#captcha")
    page.click("#captcha-waiting")
    expect(dialog.locator("#captcha-form")).to_be_visible()

    dialog.locator("[data-close-dialog]").click()

    expect(dialog).not_to_have_attribute("open", "")
    expect(dialog.locator("*")).to_have_count(0)


def test_positional_captcha_submits_the_clicked_image_position(page_with_captcha):
    width, height = 3200, 1600
    page, task = page_with_captcha("positional", src=png_data_uri(width, height))
    page.click("#captcha-waiting")
    image = page.locator("[data-captcha-position]")
    expect(image).to_be_visible()
    shown = image.bounding_box()
    image_pixels_per_shown_pixel = width / shown["width"]
    assert image_pixels_per_shown_pixel > 1.5

    image.click(position={"x": shown["width"] / 4, "y": shown["height"] / 2})

    wait_until(lambda: task.result is not None)
    x, y = task.result
    assert x == pytest.approx(width / 4, abs=image_pixels_per_shown_pixel)
    assert y == pytest.approx(height / 2, abs=image_pixels_per_shown_pixel)


@pytest.mark.parametrize(
    "response, expected_result",
    [("solved token", "solved token"), ({"token": "solved"}, '{"token":"solved"}')],
)
def test_interactive_captcha_talks_to_its_frame(
    page_with_captcha, live_server, response, expected_result
):
    page, task = page_with_captcha(
        "interactive", url=f"{live_server}{CAPTCHA_FRAME_PATH}", sitekey="nova <site> key"
    )
    serve_captcha_frame(page)
    dialog = page.locator("#captcha")

    page.click("#captcha-waiting")

    expect(dialog.locator(".captcha-frame-scroll")).to_be_visible()
    expect(dialog.locator(".captcha-note")).to_be_hidden()
    expect(dialog.locator(".captcha-frame-clip")).to_have_css("width", "300px")
    expect(dialog.locator(".captcha-frame-clip")).to_have_css("height", "100px")
    expect(dialog.locator("[data-captcha-frame]")).to_have_css("left", "-10px")
    expect(dialog.locator("[data-captcha-frame]")).to_have_css("top", "-20px")
    frame = page.frame(url=f"**{CAPTCHA_FRAME_PATH}")
    assert frame.evaluate("window.receivedParams.sitekey") == "nova <site> key"

    frame.evaluate(
        """([actionCode, response]) =>
            window.parent.postMessage(JSON.stringify({ actionCode, params: { response } }), "*")""",
        [SUBMIT_RESPONSE, response],
    )

    expect(dialog).not_to_have_attribute("open", "")
    assert task.result == expected_result


def test_messages_from_other_windows_are_ignored(page_with_captcha, live_server):
    page, task = page_with_captcha("interactive", url=f"{live_server}{CAPTCHA_FRAME_PATH}")
    serve_captcha_frame(page)
    page.click("#captcha-waiting")
    expect(page.locator("#captcha .captcha-frame-scroll")).to_be_visible()

    page.evaluate(
        """(actionCode) =>
            window.postMessage(JSON.stringify({ actionCode, params: { response: "forged" } }), "*")""",
        SUBMIT_RESPONSE,
    )
    page.evaluate("new Promise((resolve) => setTimeout(resolve, 200))")

    expect(page.locator("#captcha")).to_have_attribute("open", "")
    assert task.result is None


# packages.js


def test_select_all_checks_and_unchecks_every_package(signed_in_page, live_server, add_collector_package):
    page = signed_in_page
    for name in ("nova-select-1", "nova-select-2"):
        add_collector_package(name)
    page.goto(f"{live_server}/collector")
    package_count = page.locator("input[name='selected']").count()
    assert package_count >= 2

    page.check("[data-select-all]")
    expect(page.locator("input[name='selected']:checked")).to_have_count(package_count)

    page.uncheck("[data-select-all]")
    expect(page.locator("input[name='selected']:checked")).to_have_count(0)


def test_selected_links_are_skipped_together(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    package_id = add_collector_package("nova-skip")
    other_package = add_collector_package("nova-skip-other")
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{package_id}")
    page.click(f"#package-toggle-{other_package}")
    details = page.locator(f"#package-details-{package_id}")
    checked = details.locator("input[name='selected_links']:checked")
    expect(details.locator("input[name='selected_links']")).to_have_count(3)
    expect(details.locator(".link-bulk-actions")).to_be_hidden()

    details.locator("[data-select-links]").check()
    expect(checked).to_have_count(3)
    expect(page.locator(f"#package-details-{other_package} input[name='selected_links']:checked")).to_have_count(0)
    details.locator("input[name='selected_links']").nth(1).uncheck()
    with page.expect_response(lambda response: response.url.endswith("/fragments/packages/collector") or "collector?" in response.url):
        page.evaluate("document.body.dispatchEvent(new Event('packagesChanged'))")
    expect(checked).to_have_count(2)

    page.click(f"#links-skip-{package_id}")

    expect(toast(page, "Skipped")).to_be_visible()
    expect(details.locator(".badge", has_text="skipped")).to_have_count(2)
    expect(checked).to_have_count(0)
    links = sorted(pyload_core.api.get_package_data(package_id).links, key=lambda link: link.order)
    assert [link.status == 4 for link in links] == [True, False, True]


def test_selected_links_are_offered_skip_or_unskip_only_if_one_of_them_can_take_it(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    package_id = add_collector_package("nova-takes")
    links = pyload_core.api.get_package_data(package_id).links
    skipped, queued, _ = sorted(links, key=lambda link: link.order)
    pyload_core.api.skip_files([skipped.fid])
    page.goto(f"{live_server}/collector?expanded={package_id}")
    skip = page.locator(f"#links-skip-{package_id}")
    unskip = page.locator(f"#links-unskip-{package_id}")

    page.check(f"#file-{skipped.fid} > input")
    expect(unskip).to_be_visible()
    expect(skip).to_be_hidden()

    page.check(f"#file-{queued.fid} > input")
    expect(unskip).to_be_visible()
    expect(skip).to_be_visible()

    page.uncheck(f"#file-{skipped.fid} > input")
    expect(unskip).to_be_hidden()
    expect(skip).to_be_visible()


def test_package_menu_opens_under_its_button_and_closes_after_an_action(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    package_id = add_collector_package("nova-menu")
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{package_id}")
    button = page.locator(f"#package-more-{package_id}")
    menu = page.locator(f"#package-menu-{package_id}")
    first_link = page.locator(f"#package-details-{package_id} .link-name").first
    expect(first_link).to_have_text("nova-menu-a.bin")
    expect(menu).to_be_hidden()

    button.click()

    expect(menu).to_be_visible()
    button_box, menu_box = button.bounding_box(), menu.bounding_box()
    assert menu_box["x"] == pytest.approx(button_box["x"], abs=1)
    assert 0 <= menu_box["y"] - (button_box["y"] + button_box["height"]) < 10

    page.click(f"#package-reverse-{package_id}")

    expect(first_link).to_have_text("nova-menu-c.bin")
    expect(menu).to_be_hidden()


def test_open_package_menu_stays_open_when_the_list_is_refreshed(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    package_id = add_collector_package("nova-menu-refreshed")
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{package_id}")
    page.click(f"#package-more-{package_id}")
    add_collector_package("nova-menu-other")

    assert refresh_packages(page).status == 200

    expect(page.locator(".package-name", has_text="nova-menu-other")).to_be_visible()
    expect(page.locator(f"#package-menu-{package_id}")).to_be_visible()


@pytest.fixture
def open_package_links(signed_in_page, live_server, add_collector_package):
    package_id = add_collector_package("nova-link-selection")
    signed_in_page.goto(f"{live_server}/collector")
    signed_in_page.click(f"#package-toggle-{package_id}")
    links = signed_in_page.locator(f"#package-details-{package_id} .link")
    expect(links).to_have_count(3)
    return links


def test_click_on_a_link_selects_it(open_package_links):
    links = open_package_links

    links.nth(1).locator(".link-name").click()

    expect(links.locator("input[name='selected_links']:checked")).to_have_count(1)
    expect(links.nth(1).locator("input[name='selected_links']")).to_be_checked()


def test_shift_click_selects_the_links_in_between(open_package_links):
    links = open_package_links

    links.nth(0).locator(".link-name").click()
    links.nth(2).locator(".link-name").click(modifiers=["Shift"])

    expect(links.locator("input[name='selected_links']:checked")).to_have_count(3)


def test_dragging_a_package_below_another_reorders_it(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    first, second, third = (add_collector_package(f"nova-drag-{n}") for n in (1, 2, 3))
    page.goto(f"{live_server}/collector")
    target = page.locator(f"#package-{third}")
    lower_half = {"x": 20, "y": target.bounding_box()["height"] - 4}

    page.locator(f"#package-{first} > .package-summary [data-drag-handle]").drag_to(
        target, target_position=lower_half
    )

    wait_until(lambda: collector_order(pyload_core, {first, second, third}) == [second, third, first])
    expect(page.locator("body")).not_to_have_class(re.compile("is-dragging"))
    expect(page.locator("[data-sortable-item].dragging")).to_have_count(0)
    shown = page.locator(".package-list > li").evaluate_all("items => items.map(item => item.id)")
    assert [f"package-{pid}" for pid in (second, third, first)] == [
        item for item in shown if item in {f"package-{pid}" for pid in (first, second, third)}
    ]


def test_package_dropped_on_a_link_of_an_open_package_lands_next_to_that_package(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    dragged, open_package = (add_collector_package(f"nova-nested-{n}") for n in (1, 2))
    last_link = max(
        pyload_core.api.get_package_data(open_package).links, key=lambda link: link.order
    )
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{open_package}")
    target = page.locator(f"#file-{last_link.fid}")
    expect(target).to_be_visible()

    page.locator(f"#package-{dragged} > .package-summary [data-drag-handle]").drag_to(target)

    wait_until(lambda: collector_order(pyload_core, {dragged, open_package}) == [open_package, dragged])


def test_dragging_a_link_reorders_it_inside_its_package(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    package_id = add_collector_package("nova-drag-links")

    def link_ids():
        links = pyload_core.api.get_package_data(package_id).links
        return [link.fid for link in sorted(links, key=lambda link: link.order)]

    first, second, third = link_ids()
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{package_id}")
    target = page.locator(f"#file-{first}")
    expect(target).to_be_visible()

    page.locator(f"#file-{third} [data-drag-handle]").drag_to(
        target, target_position={"x": 20, "y": 2}
    )

    wait_until(lambda: link_ids() == [third, first, second])
    expect(page.locator(f"#package-toggle-{package_id}")).to_have_attribute("aria-expanded", "true")


# settings.js


def test_plugin_filter_narrows_the_menu(signed_in_page, live_server):
    page = signed_in_page
    page.goto(f"{live_server}/settings?tab=plugins")
    shown = page.locator("#plugin-menu [data-menu-item]:visible")
    shown_groups = page.locator("#plugin-menu [data-menu-group]:visible > summary")
    open_groups = page.locator("#plugin-menu [data-menu-group][open]:visible > summary")
    empty_note = page.locator("#plugin-menu [data-menu-empty]")
    group_count = shown_groups.count()
    addon_count = shown.count()
    expect(open_groups).to_have_text([re.compile("Addons")])

    page.fill("#plugin-search", "  megaco  ")
    expect(shown).to_have_text(["MegaCoNz", "MegaCoNzFolder"])
    expect(shown_groups).to_have_text([re.compile("Downloaders"), re.compile("Decrypters")])
    expect(open_groups).to_have_count(2)
    expect(empty_note).to_be_hidden()

    page.fill("#plugin-search", "megaconzf")
    expect(shown).to_have_text(["MegaCoNzFolder"])
    expect(shown_groups).to_have_text([re.compile("Decrypters")])

    page.fill("#plugin-search", "no such plugin anywhere")
    expect(shown).to_have_count(0)
    expect(shown_groups).to_have_count(0)
    expect(empty_note).to_be_visible()

    page.fill("#plugin-search", "")
    expect(shown_groups).to_have_count(group_count)
    expect(open_groups).to_have_text([re.compile("Addons")])
    expect(shown).to_have_count(addon_count)
    expect(empty_note).to_be_hidden()


def test_search_leaves_a_group_as_the_user_had_it(signed_in_page, live_server):
    page = signed_in_page
    page.goto(f"{live_server}/settings?tab=plugins")
    open_groups = page.locator("#plugin-menu [data-menu-group][open]:visible > summary")
    page.locator("#plugin-menu summary", has_text="Addons").click()
    page.locator("#plugin-menu summary", has_text="Extractors").click()
    expect(open_groups).to_have_text([re.compile("Extractors")])

    page.fill("#plugin-search", "medialib")
    expect(open_groups).to_have_text([re.compile("Addons")])
    page.fill("#plugin-search", "")

    expect(open_groups).to_have_text([re.compile("Extractors")])


def test_section_of_a_closed_group_is_opened_from_the_menu(signed_in_page, live_server):
    page = signed_in_page
    page.goto(f"{live_server}/settings?tab=plugins")
    group = page.locator("#plugin-menu [data-menu-group]", has=page.locator("summary", has_text="Extractors"))
    item = group.locator("[data-menu-item]", has_text="UnRar")
    expect(item).to_be_hidden()

    group.locator("summary").click()
    item.click()

    expect(item).to_have_attribute("aria-current", "true")
    expect(page.locator("#config-form h2")).to_have_text("UnRar")


def test_clicked_menu_section_becomes_the_current_one(signed_in_page, live_server):
    page = signed_in_page
    page.goto(f"{live_server}/settings")
    items = page.locator("[data-menu] [data-menu-item]")
    expect(items.first).to_have_attribute("aria-current", "true")

    items.nth(1).click()

    expect(items.nth(1)).to_have_attribute("aria-current", "true")
    expect(page.locator("[data-menu] [aria-current]")).to_have_count(1)
    expect(page.locator("#config-form h2")).to_have_text(items.nth(1).inner_text())


def test_path_chooser_fills_the_browsed_field(signed_in_page, live_server):
    page = signed_in_page
    page.goto(f"{live_server}/settings")
    page.click("[data-menu-item^='general ']")
    field = page.locator("#option-storage_folder")
    expect(field).to_be_visible()
    chooser = page.locator("#path-chooser")

    page.click("[data-browse-input='option-storage_folder']")
    expect(chooser).to_have_attribute("open", "")
    started_in = chooser.locator(".path-current").inner_text()
    chooser.get_by_role("button", name="Parent folder").click()
    expect(chooser.locator(".path-current")).not_to_have_text(started_in)
    parent = chooser.locator(".path-current").inner_text()
    chooser.locator(".dialog-actions [data-choose-path]").click()

    expect(chooser).not_to_have_attribute("open", "")
    expect(field).to_have_value(parent)
    assert parent != started_in


def test_account_links_are_a_menu_at_the_width_of_a_phone(signed_in_page):
    page = signed_in_page
    links = page.locator("#user-menu :is(a, button)")
    expect(links).to_have_text([ADMIN["username"], "Info", "Logout"])
    for link in links.all():
        expect(link).to_be_visible()
    expect(page.locator("#user-menu-open")).to_be_hidden()

    page.set_viewport_size({"width": 375, "height": 812})

    for link in links.all():
        expect(link).to_be_hidden()
    page.click("#user-menu-open")
    for link in links.all():
        expect(link).to_be_visible()


def test_options_of_the_status_bar_are_a_menu_and_a_phone_leaves_words_out(signed_in_page):
    page = signed_in_page
    options = page.locator("#status-options > *")
    left_out = page.locator("#status :is(.status-prefix, .status-total)")
    expect(options).to_have_count(3)
    expect(left_out).to_have_count(3)
    for hidden in options.all():
        expect(hidden).to_be_hidden()
    for shown in left_out.all():
        expect(shown).to_be_visible()

    page.click("#status-more")

    for option in options.all():
        expect(option).to_be_visible()

    page.set_viewport_size({"width": 375, "height": 812})

    for hidden in left_out.all():
        expect(hidden).to_be_hidden()


def test_open_status_menu_stays_open_when_the_status_bar_is_refreshed(
    signed_in_page, pyload_core, monkeypatch
):
    page = signed_in_page
    page.click("#status-more")
    was_paused = pyload_core.thread_manager.pause
    monkeypatch.setattr(pyload_core.thread_manager, "pause", not was_paused)

    with page.expect_response(lambda response: STATUS_FRAGMENT in response.url) as refresh:
        page.evaluate("htmx.trigger(document.body, 'statusChanged')")

    assert refresh.value.status == 200
    expect(page.locator("#queue-state")).to_contain_text("Running" if was_paused else "Paused")
    expect(page.locator("#toggle-proxy")).to_be_visible()


def test_closed_dialog_leaves_the_focus_on_the_button_of_the_menu_it_was_opened_from(signed_in_page):
    page = signed_in_page
    page.click("#status-more")
    page.click("#limits-open")
    expect(page.locator("#limits-max-downloads")).to_be_focused()

    page.keyboard.press("Escape")

    expect(page.locator("#status-more")).to_be_focused()


def test_closed_dialog_copes_with_a_menu_whose_package_is_gone(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    errors = []
    page.on("pageerror", lambda error: errors.append(error.message))
    package_id = add_collector_package("nova-menu-gone")
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{package_id}")
    page.click(f"#package-more-{package_id}")
    page.focus(f"#package-recheck-{package_id}")
    page.keyboard.press("a")
    expect(page.locator("#add-package")).to_have_attribute("open", "")
    pyload_core.api.delete_packages([package_id])
    refresh_packages(page)
    expect(page.locator(f"#package-more-{package_id}")).to_have_count(0)
    #: The page handles the close of a dialog after the dialog is closed
    page.evaluate(
        """document.getElementById("add-package").addEventListener("close", () => {
            window.closeWasHandled = true;
        })"""
    )

    page.keyboard.press("Escape")

    page.wait_for_function("window.closeWasHandled")
    assert errors == []


def test_open_account_menu_is_closed_when_the_page_gets_wider_than_a_phone(signed_in_page):
    page = signed_in_page
    open_menu = page.locator("#user-menu:popover-open")
    page.set_viewport_size({"width": 375, "height": 812})
    page.click("#user-menu-open")
    expect(open_menu).to_have_count(1)

    page.set_viewport_size({"width": 1280, "height": 800})

    expect(open_menu).to_have_count(0)
    expect(page.locator("#user-menu a").first).to_be_visible()


def test_reloading_the_account_info_logs_no_error_in_the_console(signed_in_page, live_server):
    page = signed_in_page
    logged = []
    page.on("console", lambda message: logged.append(message.text))
    page.goto(f"{live_server}/settings?tab=accounts")

    with page.expect_response(lambda response: "accounts?refresh=1" in response.url):
        page.click("#accounts-refresh")

    assert not [text for text in logged if "hx-disabled-elt" in text]


def test_api_key_times_use_the_browser_time_zone(signed_in_page, live_server, app, pyload_core, admin):
    page = signed_in_page
    page.goto(f"{live_server}/settings?tab=users")
    page.click(f"#user-apikeys-{admin.id}")
    page.fill("#apikey-name", "nova browser key")
    page.fill("#apikey-password", ADMIN["password"])
    page.fill("#apikey-expires", "2031-05-06T07:08")

    page.click("#apikey-submit")

    expect(page.locator("#new-apikey")).to_be_visible()
    expect(page.locator("#apikeys tbody tr td:nth-child(3) time")).to_have_text("2031-05-06 07:08")
    chosen = datetime(2031, 5, 6, 7, 8, tzinfo=ZoneInfo(BROWSER_TIME_ZONE))
    with app.app_context():
        keys = pyload_core.api.get_apikeys(ADMIN["username"])["data"]
    assert [key["expires_at"] for key in keys] == [int(chosen.timestamp() * 1000)]


def test_copy_button_reports_the_copied_api_key(signed_in_page, live_server, admin):
    page = signed_in_page
    page.goto(f"{live_server}/settings?tab=users")
    page.click(f"#user-apikeys-{admin.id}")
    page.fill("#apikey-name", "nova copied key")
    page.fill("#apikey-password", ADMIN["password"])
    page.click("#apikey-submit")
    new_key = page.locator("#new-apikey")
    expect(new_key).to_be_visible()

    page.click("[data-copy-from='new-apikey']")

    expect(toast(page, "Copied!")).to_be_visible()
    assert page.evaluate("window.getSelection().toString()") == new_key.input_value()


# polling


COLLECTOR_FRAGMENT = "/fragments/packages/collector"


def refresh_packages(page):
    with page.expect_response(lambda response: COLLECTOR_FRAGMENT in response.url) as refresh:
        page.evaluate("htmx.trigger(document.body, 'packagesChanged')")
    return refresh.value


def test_chosen_order_sorts_the_list_and_stays_when_the_list_is_refreshed(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    add_collector_package("nova sort b")
    add_collector_package("nova sort a")
    page.goto(f"{live_server}/collector")
    names = page.locator(".package-name", has_text="nova sort")
    expect(names).to_have_text(["nova sort b", "nova sort a"])
    page.locator(".package-toggle", has_text="nova sort b").click()
    expect(page.locator(".package-details")).to_have_count(1)

    page.select_option("#package-sort", "name")
    expect(names).to_have_text(["nova sort a", "nova sort b"])
    refresh_packages(page)

    expect(names).to_have_text(["nova sort a", "nova sort b"])
    expect(page.locator("#package-sort")).to_have_value("name")
    expect(page.locator(".package-details")).to_have_count(1)


def test_unreachable_server_gets_a_page_that_reloads_once_it_answers(browser, live_server, admin):
    context = browser.new_context(service_workers="allow")
    page = context.new_page()
    page.clock.install()
    sign_in(page, live_server)
    page.wait_for_function("navigator.serviceWorker.controller !== null")

    context.set_offline(True)
    page.goto(f"{live_server}/queue")
    expect(page.locator("h1")).to_have_text("Server not reachable")

    context.set_offline(False)
    page.clock.run_for(OFFLINE_RETRY_MS)
    expect(page).to_have_title("Downloads - pyLoadarr")
    context.close()


def test_offline_page_opened_by_its_address_does_not_ask_whether_the_server_answers(
    page, live_server
):
    page.clock.install()
    page.goto(f"{live_server}/offline")
    requests = []
    page.on("request", lambda request: requests.append(request))

    page.clock.run_for(OFFLINE_RETRY_MS)
    page.evaluate("0")

    assert requests == []


STATUS_FRAGMENT = "/fragments/status"
IDLE_POLL_MS = 10000
POLL_DELAY_MARGIN_MS = 500


def record_status_requests(page):
    requests = []
    page.on(
        "request",
        lambda request: requests.append(request) if STATUS_FRAGMENT in request.url else None,
    )

    def count():
        page.evaluate("0")
        return len(requests)

    return count


def test_idle_page_polls_only_every_ten_seconds(page, live_server, admin):
    page.clock.install()
    sign_in(page, live_server)
    status_requests = record_status_requests(page)

    with page.expect_response(lambda response: STATUS_FRAGMENT in response.url):
        page.clock.run_for(STATUS_POLL_MS + POLL_DELAY_MARGIN_MS)
    page.clock.run_for(IDLE_POLL_MS - STATUS_POLL_MS)
    assert status_requests() == 1

    page.clock.run_for(STATUS_POLL_MS)
    wait_until(lambda: status_requests() == 2)


def follows_the_stream(page):
    page.wait_for_function(
        "changeStream.readyState === EventSource.OPEN && lastStreamEvent > 0"
    )


def test_change_on_the_server_reaches_the_page_through_the_stream(
    page, live_server, admin, add_captcha, change_stream
):
    sign_in(page, live_server)
    follows_the_stream(page)

    add_captcha()

    expect(page).to_have_title("(!) Dashboard - pyLoadarr", timeout=1500)


def test_page_that_follows_the_stream_does_not_poll(page, live_server, admin, change_stream):
    page.clock.install()
    with page.expect_response(lambda response: STATUS_FRAGMENT in response.url):
        sign_in(page, live_server)
    follows_the_stream(page)
    status_requests = record_status_requests(page)

    page.clock.run_for(3 * STATUS_POLL_MS)
    quiet_since = page.evaluate("Date.now()")
    wait_until(lambda: page.evaluate("lastStreamEvent") >= quiet_since)
    page.clock.run_for(3 * STATUS_POLL_MS)

    assert status_requests() == 0


def test_page_polls_only_while_an_open_stream_brings_no_events(page, live_server, admin):
    page.add_init_script(
        "window.EventSource = class extends EventTarget {"
        " static OPEN = 1; readyState = 1; close() {} };"
    )
    page.clock.install()
    sign_in(page, live_server)
    status_requests = record_status_requests(page)

    page.clock.run_for(STATUS_POLL_MS + POLL_DELAY_MARGIN_MS)
    wait_until(lambda: status_requests() == 1)

    page.clock.run_for(IDLE_POLL_MS - STATUS_POLL_MS)
    page.evaluate("changeStream.dispatchEvent(new Event('downloadsChanged'))")
    page.clock.run_for(2 * STATUS_POLL_MS)
    assert status_requests() == 1


def test_change_during_a_drag_is_shown_once_the_drag_is_over(
    page, live_server, admin, add_collector_package, change_stream
):
    sign_in(page, live_server)
    with page.expect_response(lambda response: COLLECTOR_FRAGMENT in response.url):
        page.goto(f"{live_server}/collector")
    added = page.locator(".package-name", has_text="nova-during-drag")

    page.evaluate("document.body.classList.add('is-dragging')")
    add_collector_package("nova-during-drag")
    page.wait_for_timeout(300)
    expect(added).to_have_count(0)

    page.evaluate(
        "document.body.classList.remove('is-dragging');"
        "document.body.dispatchEvent(new Event('dragend'))"
    )
    expect(added).to_be_visible()


def test_hidden_page_stops_following_the_stream(page, live_server, admin, change_stream):
    stub_notifications(page)
    sign_in(page, live_server)
    follows_the_stream(page)

    page.evaluate("window.isPageHidden = true; document.dispatchEvent(new Event('visibilitychange'))")

    assert page.evaluate("changeStream") is None


def test_unchanged_refresh_leaves_the_page_alone_and_a_changed_one_updates_it(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    add_collector_package("nova-polled")
    page.goto(f"{live_server}/collector")
    assert refresh_packages(page).status == 200
    page.evaluate("document.querySelector('#packages').dataset.untouched = 'yes'")

    unchanged = refresh_packages(page)

    assert unchanged.status == 304
    assert unchanged.request.headers["if-none-match"]
    expect(page.locator("#packages")).to_have_attribute("data-untouched", "yes")
    expect(toast(page, "304")).to_have_count(0)

    add_collector_package("nova-polled-later")
    changed = refresh_packages(page)

    assert changed.status == 200
    expect(page.locator(".package-name", has_text="nova-polled-later")).to_be_visible()
    expect(page.locator("#packages")).not_to_have_attribute("data-untouched", "yes")


def test_refresh_after_a_failed_action_asks_for_everything(signed_in_page, live_server, add_collector_package):
    page = signed_in_page
    package_id = add_collector_package("nova-polled-failing")
    page.goto(f"{live_server}/collector")
    refresh_packages(page)
    assert "if-none-match" in refresh_packages(page).request.headers
    page.route("**/recheck", lambda route: route.abort())
    page.click(f"#package-toggle-{package_id}")
    page.click(f"#package-more-{package_id}")
    page.click(f"#package-recheck-{package_id}")
    expect(toast(page, "Server not reachable")).to_be_visible()

    refresh = refresh_packages(page)

    assert "if-none-match" not in refresh.request.headers
    assert refresh.status == 200


def test_search_narrows_the_packages_and_stays_through_a_refresh(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    add_collector_package("nova-apple")
    add_collector_package("nova-banana")
    page.goto(f"{live_server}/collector")
    apple = page.locator(".package-name", has_text="nova-apple")
    banana = page.locator(".package-name", has_text="nova-banana")

    page.fill("#package-search", "APPLE")

    expect(banana).to_have_count(0)
    expect(apple).to_be_visible()
    expect(page.locator("#package-matches")).to_contain_text("1 /")

    refresh = refresh_packages(page)

    assert "search=APPLE" in refresh.url
    expect(banana).to_have_count(0)
    expect(page.locator("#package-search")).to_have_value("APPLE")

    page.fill("#package-search", "")

    expect(banana).to_be_visible()
    expect(page.locator("#package-matches")).to_have_count(0)


def test_key_a_opens_the_add_package_dialog_unless_a_field_has_the_focus(
    signed_in_page, live_server
):
    page = signed_in_page
    page.goto(f"{live_server}/collector")
    search = page.locator("#package-search")
    dialog = page.locator("#add-package")

    search.press("a")
    expect(search).to_have_value("a")
    expect(dialog).not_to_have_attribute("open", "")

    search.blur()
    page.keyboard.press("Control+a")
    expect(dialog).not_to_have_attribute("open", "")

    page.keyboard.press("a")
    expect(dialog).to_have_attribute("open", "")


def test_key_slash_puts_the_focus_into_the_search_field(signed_in_page, live_server):
    page = signed_in_page
    page.goto(f"{live_server}/collector")

    page.keyboard.press("/")

    expect(page.locator("#package-search")).to_be_focused()
    expect(page.locator("#package-search")).to_have_value("")


def test_key_delete_deletes_the_selected_packages_after_asking(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    kept = add_collector_package("nova kept")
    doomed = add_collector_package("nova doomed")
    page.goto(f"{live_server}/collector")
    questions = []

    def confirm(dialog):
        questions.append(dialog.message)
        dialog.accept()

    page.keyboard.press("Delete")
    assert questions == []

    page.check(f"input[name='selected'][value='{doomed}']")
    page.locator("[data-open-dialog='add-package']").click()
    page.locator("#add-package [data-close-dialog]").first.focus()
    page.on("dialog", confirm)
    page.keyboard.press("Delete")
    assert questions == []

    page.keyboard.press("Escape")
    page.locator(f"input[name='selected'][value='{doomed}']").focus()
    page.keyboard.press("Delete")

    expect(page.locator(f"#package-{doomed}")).to_have_count(0)
    expect(page.locator(f"#package-{kept}")).to_be_visible()
    assert questions == ["Delete the selected packages?"]


def test_key_delete_deletes_the_selected_links_of_an_open_package(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    package_id = add_collector_package("nova links")
    page.goto(f"{live_server}/collector")
    page.click(f"#package-toggle-{package_id}")
    links = page.locator(f"#package-{package_id} .link")
    questions = []

    def confirm(dialog):
        questions.append(dialog.message)
        dialog.accept()

    page.on("dialog", confirm)
    links.first.locator("input[name='selected_links']").check()
    page.keyboard.press("Delete")

    expect(links).to_have_count(2)
    assert questions == ["Delete the selected links?"]


def test_state_chip_narrows_the_packages_and_stays_through_a_refresh(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    add_collector_package("nova-waiting")
    failed_package = add_collector_package("nova-failed")
    link_id = pyload_core.api.get_package_data(failed_package).links[0].fid
    pyfile = pyload_core.files.get_file(link_id)
    pyfile.set_status("failed")
    pyfile.release()
    page.goto(f"{live_server}/collector")
    waiting = page.locator(".package-name", has_text="nova-waiting")
    failed = page.locator(".package-name", has_text="nova-failed")

    page.locator(".chip", has_text="Failed").click()

    expect(waiting).to_have_count(0)
    expect(failed).to_be_visible()

    refresh = refresh_packages(page)

    assert "state=failed" in refresh.url
    expect(waiting).to_have_count(0)
    expect(page.locator("input[name='state'][value='failed']")).to_be_checked()

    page.locator(".chip", has_text="All").click()

    expect(waiting).to_be_visible()


def test_search_keeps_the_typed_text_and_the_focus_while_the_list_updates(
    signed_in_page, live_server, add_collector_package
):
    page = signed_in_page
    add_collector_package("nova-typed")
    page.goto(f"{live_server}/collector")
    search = page.locator("#package-search")

    search.press_sequentially("nova-ty", delay=120)

    expect(search).to_have_value("nova-ty")
    expect(search).to_be_focused()
    expect(page.locator(".package-name", has_text="nova-typed")).to_be_visible()


# files


@pytest.fixture
def storage_folder(pyload_core, tmp_path):
    original = pyload_core.config.get("general", "storage_folder")
    pyload_core.config.set("general", "storage_folder", str(tmp_path))
    yield tmp_path
    pyload_core.config.set("general", "storage_folder", original)


def test_file_is_deleted_only_after_confirming(signed_in_page, live_server, storage_folder):
    page = signed_in_page
    (storage_folder / "package").mkdir()
    (storage_folder / "package" / "doomed.bin").write_bytes(b"doomed")
    (storage_folder / "package" / "kept.bin").write_bytes(b"kept")
    page.goto(f"{live_server}/files?path=package")
    delete_doomed = page.get_by_role("button", name="Delete: doomed.bin")
    questions = []

    def answer(dialog, accept):
        questions.append(dialog.message)
        dialog.accept() if accept else dialog.dismiss()

    page.once("dialog", lambda dialog: answer(dialog, accept=False))
    delete_doomed.click()

    assert questions == ["Delete this file? doomed.bin"]
    assert (storage_folder / "package" / "doomed.bin").exists()

    page.once("dialog", lambda dialog: answer(dialog, accept=True))
    delete_doomed.click()

    expect(toast(page, "Deleted")).to_be_visible()
    expect(page.locator(".file-name", has_text="doomed.bin")).to_have_count(0)
    expect(page.locator(".file-name", has_text="kept.bin")).to_be_visible()
    assert not (storage_folder / "package" / "doomed.bin").exists()
    assert (storage_folder / "package" / "kept.bin").exists()


def test_file_times_use_the_browser_time_zone(signed_in_page, live_server, storage_folder):
    page = signed_in_page
    changed = datetime(2031, 5, 6, 7, 8, tzinfo=ZoneInfo(BROWSER_TIME_ZONE))
    (storage_folder / "timed.bin").write_bytes(b"timed")
    os.utime(storage_folder / "timed.bin", (changed.timestamp(), changed.timestamp()))

    page.goto(f"{live_server}/files")

    assert page.locator("time[data-local-time]").text_content() == "2031-05-06 07:08"


# captcha notifications


NOTIFY_SETTING = "pyload.notifyAboutCaptchas"


def stub_notifications(page, permission="default", answer="granted", setting=None):
    """Replaces the browser's notifications by a recording stand-in and lets a test hide the page."""
    remembered = f"localStorage.setItem('{NOTIFY_SETTING}', '{setting}');" if setting else ""
    page.add_init_script(
        f"""
        {remembered}
        window.shownNotifications = [];
        window.Notification = class {{
          static permission = "{permission}";
          static requestPermission = async () => (Notification.permission = "{answer}");
          constructor(title, options) {{
            Object.assign(this, {{ title, ...options, listeners: {{}}, isClosed: false }});
            window.shownNotifications.push(this);
          }}
          addEventListener(type, listener) {{ this.listeners[type] = listener; }}
          close() {{ this.isClosed = true; }}
        }};
        Object.defineProperty(document, "visibilityState", {{
          get: () => (window.isPageHidden ? "hidden" : "visible"),
        }});
        """
    )


def shown_notifications(page):
    return page.evaluate(
        "window.shownNotifications.map(({ title, body, isClosed }) => ({ title, body, isClosed }))"
    )


def test_hidden_page_notifies_about_a_new_captcha_and_opens_it_on_click(
    page, live_server, admin, pyload_core, add_captcha
):
    stub_notifications(page, permission="granted", setting="on")
    page.clock.install()
    sign_in(page, live_server)
    page.evaluate("window.isPageHidden = true")

    task = add_captcha()
    skip_to_next_status_poll(page)

    wait_until(lambda: shown_notifications(page), timeout=1)
    assert shown_notifications(page) == [
        {"title": "Dashboard - pyLoadarr", "body": "New Captcha Request", "isClosed": False}
    ]

    page.evaluate("window.shownNotifications[0].listeners.click()")

    expect(page.locator("#captcha-form")).to_be_visible()

    pyload_core.captcha_manager.remove_task(task)
    skip_to_next_status_poll(page)

    wait_until(lambda: shown_notifications(page)[0]["isClosed"], timeout=1)


def test_visible_page_shows_no_desktop_notification(page, live_server, admin, add_captcha):
    stub_notifications(page, permission="granted", setting="on")
    page.clock.install()
    sign_in(page, live_server)

    add_captcha()
    skip_to_next_status_poll(page)

    expect(toast(page, "New Captcha Request")).to_be_visible(timeout=1000)
    assert shown_notifications(page) == []


@pytest.mark.parametrize(
    "permission, setting, watches",
    [
        ("granted", "on", True),
        ("granted", None, False),
        ("denied", "on", False),
    ],
)
def test_page_watches_in_background_only_with_permission_and_setting(
    page, live_server, admin, permission, setting, watches
):
    stub_notifications(page, permission=permission, setting=setting)

    sign_in(page, live_server)

    assert page.evaluate("document.documentElement.hasAttribute('data-watch-in-background')") is watches


def test_hidden_page_that_does_not_watch_neither_polls_nor_notifies(page, live_server, admin, add_captcha):
    stub_notifications(page, permission="granted", setting="off")
    page.clock.install()
    sign_in(page, live_server)
    page.evaluate("window.isPageHidden = true")
    status_requests = []
    page.on(
        "request",
        lambda request: status_requests.append(request) if "/fragments/status" in request.url else None,
    )

    add_captcha()
    skip_to_next_status_poll(page)
    page.wait_for_timeout(200)

    assert status_requests == []
    assert shown_notifications(page) == []


def test_notify_choice_asks_the_browser_and_is_remembered(page, live_server, admin, add_captcha):
    stub_notifications(page, answer="granted")
    add_captcha()
    sign_in(page, live_server)
    page.click("#captcha-waiting")
    choice = page.locator("[data-notify-about-captchas]")
    expect(choice).to_be_visible()
    expect(choice).not_to_be_checked()

    choice.check()

    expect(page.locator("html")).to_have_attribute("data-watch-in-background", "")
    assert page.evaluate(f"localStorage.getItem('{NOTIFY_SETTING}')") == "on"
    expect(choice).to_be_checked()

    choice.uncheck()

    expect(page.locator("html")).not_to_have_attribute("data-watch-in-background", "")
    assert page.evaluate(f"localStorage.getItem('{NOTIFY_SETTING}')") == "off"


def test_notify_choice_stays_off_when_the_browser_refuses(page, live_server, admin, add_captcha):
    stub_notifications(page, answer="denied")
    add_captcha()
    sign_in(page, live_server)
    page.click("#captcha-waiting")
    choice = page.locator("[data-notify-about-captchas]")

    choice.click()

    expect(toast(page, "The browser does not allow notifications from this page.")).to_be_visible()
    expect(choice).not_to_be_checked()
    assert page.evaluate(f"localStorage.getItem('{NOTIFY_SETTING}')") == "off"


def test_notify_choice_is_hidden_where_the_browser_cannot_notify(page, live_server, admin, add_captcha):
    page.add_init_script("delete window.Notification;")
    add_captcha()
    sign_in(page, live_server)

    page.click("#captcha-waiting")

    expect(page.locator("#captcha-form")).to_be_visible()
    expect(page.locator("[data-notify-choice]")).to_be_hidden()


@pytest.fixture
def stored_limits(pyload_core):
    config = pyload_core.config
    stored = {option: config.get("download", option) for option in ("max_downloads", "chunks")}
    yield stored
    for option, value in stored.items():
        config.set("download", option, value)


def test_download_limits_are_changed_from_the_status_bar(signed_in_page, pyload_core, stored_limits):
    page = signed_in_page
    dialog = page.locator("#limits")

    page.click("#status-more")
    page.click("#limits-open")
    expect(dialog).to_have_attribute("open", "")
    expect(dialog.locator("#limits-max-downloads")).to_be_focused()
    dialog.locator("#limits-max-downloads").fill("6")
    dialog.locator("#limits-chunks").fill("2")
    dialog.locator("#limits-submit").click()

    expect(dialog).not_to_have_attribute("open", "")
    expect(toast(page, "Limits saved")).to_be_visible()
    expect(page.locator("#limits-open")).to_contain_text("6 downloads")
    expect(page.locator("#limits-open")).to_contain_text("2 connections")
    assert pyload_core.config.get("download", "max_downloads") == 6
    assert pyload_core.config.get("download", "chunks") == 2


@pytest.fixture
def named_by_the_online_check(pyload_core, monkeypatch):
    names = {}

    def poll_results(rid):
        statuses = {
            url: OnlineStatus(name=name, plugin="NovaHoster", packagename="unknown", status=2, size=1)
            for url, name in names.items()
        }
        return OnlineCheck(rid=-1, data=statuses)

    monkeypatch.setattr(pyload_core.api, "check_online_status", lambda urls: OnlineCheck(rid=5, data={}))
    monkeypatch.setattr(pyload_core.api, "poll_results", poll_results)
    yield names
    added = [package.pid for package in pyload_core.api.get_collector() if package.name.startswith("Zorblax")]
    pyload_core.api.delete_packages(added)


def add_package_in_the_dialog(page, name, link):
    page.click("[data-open-dialog='add-package']")
    dialog = page.locator("#add-package")
    dialog.locator("#add-package-name").fill(name)
    dialog.locator("#add-package-links").fill(link)
    dialog.locator("input[name='destination'][value='collector']").check()
    dialog.locator("#add-package-submit").click()
    expect(dialog).not_to_have_attribute("open", "")


def test_only_the_new_links_are_added_after_the_question_about_known_ones(
    signed_in_page, live_server, pyload_core, add_collector_package
):
    page = signed_in_page
    add_collector_package("nova-known")
    page.goto(f"{live_server}/collector")
    page.click("[data-open-dialog='add-package']")
    dialog = page.locator("#add-package")
    dialog.locator("#add-package-name").fill("nova fresh")
    dialog.locator("#add-package-links").fill(
        "http://localhost/nova-known-a.bin\nhttp://localhost/nova-fresh.bin"
    )
    dialog.locator("input[name='destination'][value='collector']").check()

    dialog.locator("#add-package-submit").click()
    expect(dialog.locator(".duplicate-link")).to_have_text(
        ["http://localhost/nova-known-a.bin"]
    )
    dialog.locator("#add-package-new").click()

    expect(dialog).not_to_have_attribute("open", "")
    (package,) = (
        package
        for package in pyload_core.api.get_collector()
        if package.name == "nova fresh"
    )
    links = pyload_core.api.get_package_data(package.pid).links
    pyload_core.api.delete_packages([package.pid])
    assert [link.url for link in links] == ["http://localhost/nova-fresh.bin"]


def test_package_added_without_a_name_is_named_after_its_file(
    signed_in_page, live_server, pyload_core, named_by_the_online_check
):
    page = signed_in_page
    link = "https://host.example/file/AbCd123"
    named_by_the_online_check[link] = "Zorblax.Station.S01E01.mkv"
    page.goto(f"{live_server}/collector")

    add_package_in_the_dialog(page, "", link)

    expect(toast(page, "Package added")).to_be_visible()
    expect(page.locator(".package-name", has_text="Zorblax.Station.S01E01")).to_be_visible()
    (package,) = (p for p in pyload_core.api.get_collector() if p.name.startswith("Zorblax"))
    assert (package.name, package.folder) == ("Zorblax.Station.S01E01", "Zorblax.Station.S01E01")
