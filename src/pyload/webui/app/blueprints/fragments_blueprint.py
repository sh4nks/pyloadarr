import datetime
import json
import os
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence, Set
from logging import getLogger
from operator import attrgetter
from typing import Any, NamedTuple

import flask
from flask.typing import ResponseReturnValue
from flask_babelplus import gettext as _
from flask_babelplus import lazy_gettext as _l
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from pyload import APPID
from pyload.core.api import Api
from pyload.core.datatypes.data import (
    CaptchaTask,
    DownloadInfo,
    FileData,
    PackageData,
    ServerStatus,
)
from pyload.core.datatypes.enums import Destination, DownloadStatus
from pyload.core.datatypes.exceptions import PackageDoesNotExists
from pyload.core.utils import format, fs
from pyload.core.utils.web import parse

from .. import file_browser, package_names
from ..auth import current_user
from ..extensions import api
from ..helpers import download_limits, render_template
from ..htmx import (
    fragment,
    not_modified_or,
    opening_dialog,
    send_fresh_csrf_token,
    with_events,
)

bp = flask.Blueprint("fragments", __name__, url_prefix="/fragments")
log = getLogger(APPID)

SERVER_ACTIONS = {
    "pause": ("pause_server", ["STATUS"]),
    "resume": ("unpause_server", ["STATUS"]),
    "stop": ("stop_queue", ["STATUS", "MODIFY"]),
    "toggle-reconnect": ("toggle_reconnect", ["STATUS"]),
    "toggle-proxy": ("toggle_proxy", ["STATUS"]),
    "restart": ("restart", ["ADMIN"]),
    "quit": ("kill", ["ADMIN"]),
}

SERVER_ACTION_MESSAGES = {
    "restart": _l("pyLoad is restarting..."),
    "quit": _l("pyLoad was shut down, goodbye!"),
}

DESTINATIONS = {"queue": Destination.QUEUE, "collector": Destination.COLLECTOR}


bp.after_request(send_fresh_csrf_token)


def render_downloads() -> str:
    downloads = api.status_downloads()
    packages = (
        api.pyload.files.get_package(download.package_id) for download in downloads
    )
    return render_template(
        "fragments/downloads.html",
        downloads=downloads,
        #: A folder link is decrypted in the Link Grabber, where its package stays
        collected={package.id for package in packages if package and not package.queue},
    )


@bp.route("/status", endpoint="status")
@fragment("LIST")
def status() -> ResponseReturnValue:
    return not_modified_or(render_template("fragments/status.html"))


@bp.route("/server/<action>", methods=["POST"], endpoint="server_action")
@fragment("LIST")
def server_action(action: str) -> ResponseReturnValue:
    if action not in SERVER_ACTIONS:
        flask.abort(404)

    method_name, perms = SERVER_ACTIONS[action]
    if not all(current_user.can(perm) for perm in perms):
        return "Forbidden", 403

    getattr(api, method_name)()
    body = render_template("fragments/status.html")
    if action not in SERVER_ACTION_MESSAGES:
        return body
    message = str(SERVER_ACTION_MESSAGES[action])
    return with_events(body, showToast={"message": message, "level": "info"})


def render_limits_form(values: Mapping[str, Any], errors: Sequence[str] = ()) -> str:
    return render_template("fragments/limits_form.html", values=values, errors=errors)


@bp.route("/limits", methods=["GET", "POST"], endpoint="limits")
@fragment("SETTINGS")
def limits() -> ResponseReturnValue:
    if flask.request.method == "GET":
        return opening_dialog(render_limits_form(download_limits()), "limits")

    form = flask.request.form
    max_downloads = form.get("max_downloads", type=int)
    chunks = form.get("chunks", type=int)
    errors = []
    if max_downloads is None or max_downloads < 1:
        errors.append(_("Enter 1 or more parallel downloads."))
    if chunks is None or chunks < 1 and chunks != -1:
        errors.append(_("Enter 1 or more connections, or -1 for no limit."))
    if errors:
        return render_limits_form(form, errors)

    api.set_config_value("download", "max_downloads", max_downloads)
    api.set_config_value("download", "chunks", chunks)
    return with_events(
        "",
        closeDialog={"id": "limits"},
        showToast={"message": _("Limits saved"), "level": "info"},
        statusChanged=True,
    )


@bp.route("/downloads", endpoint="downloads")
@fragment("LIST")
def downloads() -> ResponseReturnValue:
    return not_modified_or(render_downloads())


#: cheroot keeps one of its ten worker threads busy for every open stream
MAX_CHANGE_STREAMS = 4
CHANGE_CHECK_SECONDS = 2.0

free_change_streams = threading.BoundedSemaphore(MAX_CHANGE_STREAMS)


def change_events(versions: Mapping[str, Callable[[], object]]) -> Iterator[str]:
    """
    Server-sent events that name what changed since the last look, all of it at the
    start. An "alive" event in between shows the page that the stream gets through
    to it, and the server whether the browser still listens.
    """
    shown: dict[str, object] = {}
    while not api.pyload.exiting:
        changed = []
        for name, version_of in versions.items():
            version = version_of()
            if name not in shown or shown[name] != version:
                shown[name] = version
                changed.append(name)
        yield (
            "".join(f"event: {name}\ndata:\n\n" for name in changed)
            or "event: alive\ndata:\n\n"
        )
        time.sleep(CHANGE_CHECK_SECONDS)


@bp.route("/events", endpoint="events")
@fragment("LIST")
def events() -> ResponseReturnValue:
    if not free_change_streams.acquire(blocking=False):
        #: tells the browser not to ask again, the page goes on polling
        return "", 204

    event_manager = api.pyload.event_manager
    listener = uuid.uuid4().hex
    package_events = 0

    def package_events_so_far() -> int:
        nonlocal package_events
        package_events += len(event_manager.get_events(listener))
        return package_events

    def forget_listener() -> None:
        #: the core collects events for every listener it knows
        with event_manager.lock:
            event_manager.clients[:] = [
                client for client in event_manager.clients if client.uuid != listener
            ]

    stream = change_events(
        {
            "statusChanged": lambda: render_template("fragments/status.html"),
            "downloadsChanged": render_downloads,
            "packagesChanged": package_events_so_far,
        }
    )
    response = flask.Response(
        flask.stream_with_context(stream), mimetype="text/event-stream"
    )
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    response.call_on_close(forget_listener)
    response.call_on_close(free_change_streams.release)
    return response


class PackageTotals(NamedTuple):
    packages: int
    links: int
    links_done: int
    size: int
    size_done: int


def totals_of(packages: Sequence[PackageData]) -> PackageTotals:
    return PackageTotals(
        packages=len(packages),
        links=sum(package.linkstotal or 0 for package in packages),
        links_done=sum(package.linksdone or 0 for package in packages),
        size=sum(package.sizetotal or 0 for package in packages),
        size_done=sum(package.sizedone or 0 for package in packages),
    )


class TimeLeft(NamedTuple):
    time: str
    is_minimum: bool


def queue_time_left(status: ServerStatus) -> TimeLeft | None:
    """
    How long the queue takes at the speed it has now: a minimum while a link has no
    size yet, nothing while no size is known at all, and the running downloads alone
    while no other download starts.
    """
    if not status.speed:
        return None

    loading = [
        download
        for download in api.status_downloads()
        if download.status
        in (DownloadStatus.DOWNLOADING, DownloadStatus.WAITING, DownloadStatus.STARTING)
    ]
    waiting_bytes, waiting_unsized = (
        api.pyload.db.get_waiting_sizes() if status.download else (0, 0)
    )
    bytes_left = waiting_bytes + sum(download.bleft for download in loading)
    is_minimum = bool(waiting_unsized) or not all(download.size for download in loading)
    if is_minimum and not bytes_left:
        return None

    return TimeLeft(format.time(bytes_left // status.speed, literally=False), is_minimum)


def speed_history(speed_now: int) -> dict[str, Any] | None:
    if not api.has_service("SpeedHistory", "recent"):
        return None

    history = json.loads(api.service_call("SpeedHistory.recent", []))
    #: The line ends at the speed the tile names, the latest kept one is older
    speeds = [*history["speeds"], speed_now]
    peak = max(speeds)
    return {
        "minutes": len(speeds) * history["interval"] // 60,
        "peak": peak,
        "last_x": len(speeds) - 1,
        #: The y axis of SVG points down, 100 is the bottom of the drawing
        "points": " ".join(
            f"{x},{100 - round(100 * speed / (peak or 1))}"
            for x, speed in enumerate(speeds)
        ),
    }


def account_warnings() -> dict[str, int]:
    #: Asking the API would wait for a login that is under way, and tell every
    #: listener that the accounts changed
    accounts = [
        account
        for accounts in list(api.pyload.account_manager.accounts.values())
        for account in list(accounts.values())
    ]
    now = time.time()
    valid_until = [account.get("validuntil") or -1 for account in accounts]
    return {
        "invalid": sum(account["valid"] is False for account in accounts),
        "expired": sum(0 < until < now for until in valid_until),
        "expiring": sum(now <= until < now + 7 * 24 * 3600 for until in valid_until),
    }


def overview() -> dict[str, Any]:
    queue, collector = api.get_queue(), api.get_collector()
    status_counts = link_status_counts()
    status = api.status_server()

    def in_state(state: str, packages: Sequence[PackageData]) -> int:
        return sum(
            PACKAGE_STATES[state](status_counts[package.pid].keys())
            for package in packages
        )

    return {
        "queue": totals_of(queue),
        "collector": totals_of(collector),
        "speed": status.speed,
        "time_left": queue_time_left(status),
        "speed_history": speed_history(status.speed),
        "free_space": api.free_space() if current_user.can("STATUS") else None,
        "failed": {
            "queue": in_state("failed", queue),
            "collector": in_state("failed", collector),
        },
        "stopped": in_state("stopped", queue),
        #: The lines lead to the accounts, which are a tab of the settings
        "accounts": account_warnings()
        if current_user.can("SETTINGS") and current_user.can("ACCOUNTS")
        else {},
    }


@bp.route("/overview", endpoint="overview")
@fragment("LIST")
def overview_fragment() -> ResponseReturnValue:
    return not_modified_or(
        render_template("fragments/overview.html", overview=overview())
    )


def recent_activity() -> list[dict[str, Any]] | None:
    if not api.has_service("ActivityLog", "recent"):
        return None

    entries = json.loads(api.service_call("ActivityLog.recent", []))
    #: An entry is kept longer than its package, and an older one has no package
    packages = api.pyload.files.get_packages(
        [entry["package"] for entry in entries if "package" in entry]
    )
    #: After a restart a new package can get the id of a deleted one, with another name
    named = {(package.id, package.name): package for package in packages.values()}
    return [
        entry
        | {
            "time": datetime.datetime.fromtimestamp(entry["time"], datetime.UTC),
            "package": named.get((entry.get("package"), entry["name"])),
        }
        for entry in entries
    ]


@bp.route("/activity", endpoint="activity")
@fragment("LIST")
def activity() -> ResponseReturnValue:
    return not_modified_or(
        render_template("fragments/activity.html", activity=recent_activity())
    )


@bp.route(
    "/downloads/<int:file_id>/stop",
    methods=["POST"],
    endpoint="stop_download",
)
@fragment("MODIFY")
def stop_download(file_id: int) -> ResponseReturnValue:
    api.stop_files([file_id])
    return render_downloads()


def container_filename(original: str) -> str:
    stem, extension = os.path.splitext(original)
    safe_stem = secure_filename(stem) or f"upload-{secrets.token_hex(4)}"
    safe_extension = secure_filename(extension)
    return f"{safe_stem}.{safe_extension}" if safe_extension else safe_stem


def save_container(file: FileStorage, filename: str) -> str:
    upload_path = os.path.join(api.get_cachedir(), "upload")
    os.makedirs(upload_path, exist_ok=True)
    file_path = fs.safejoin(upload_path, container_filename(filename))
    file.save(file_path)
    return file_path


def can_be_stored(link: str) -> bool:
    #: The file database reads the name of a link the same way and fails with it
    try:
        parse.name(link)
    except ValueError:
        return False
    return True


def links_of(line: str) -> list[str]:
    #: The package gets the links a base64 encoded text stands for
    if api.has_service("Base64Links", "decode"):
        return api.service_call("Base64Links.decode", [line]).splitlines()
    return [line]


def duplicate_links(lines: list[str]) -> dict[int, tuple[str, str]]:
    """
    Maps the position of each line whose links are in a list already, were loaded
    before or are in a line before it, to the first of its links and to where that
    link is.
    """
    plugins = api.pyload.plugin_manager
    links = [plugins.parse_urls(links_of(line)) for line in lines]
    known = api.pyload.files.known_links([link for line in links for link in line])
    places = {}
    for key, (name, queue, finished) in known.items():
        if finished is None:
            place = _("Downloads") if queue else _("Link Grabber")
        else:
            loaded = time.strftime("%Y-%m-%d", time.localtime(finished))
            place = _("Loaded on %(date)s", date=loaded)
        places[key] = f"{place}: {name}"

    duplicates = {}
    for position, line in enumerate(links):
        keys = [plugins.link_key(url, plugin) for url, plugin in line]
        if all(key in places for key in keys):
            duplicates[position] = (line[0][0], places[keys[0]])
        places.update(dict.fromkeys(keys, _("Twice in these links")))

    return duplicates


def checked_file_name(link: str) -> str:
    link = links_of(link)[0]

    #: The check would decrypt a container, which the queue does again
    if api.check_urls([link]).keys() & api.pyload.plugin_manager.container_plugins:
        return link

    #: Many URLs carry no file name, the hoster's online check knows it
    names = {}
    result_id = api.check_online_status([link]).rid
    give_up = time.monotonic() + 10
    while result_id != -1 and time.monotonic() < give_up:
        time.sleep(0.1)
        check = api.poll_results(result_id)
        names.update({url: status.name for url, status in check.data.items()})
        result_id = check.rid

    return names.get(link) or link


@bp.route("/packages", methods=["POST"], endpoint="add_package")
@fragment("ADD")
def add_package() -> ResponseReturnValue:
    form = flask.request.form
    name = form.get("name", "").strip()
    links = [
        link.strip() for link in form.get("links", "").splitlines() if link.strip()
    ]
    password = form.get("password", "").strip()
    destination = DESTINATIONS.get(form.get("destination", ""), Destination.QUEUE)
    container = flask.request.files.get("container")
    container_name = container.filename if container else None

    errors = [
        _("This link cannot be read: %(link)s", link=link)
        for link in links
        if not can_be_stored(link)
    ]
    if not links and not container_name:
        errors.append(_("Add at least one link or a container file."))
    if errors:
        return render_template(
            "fragments/add_package_form.html", errors=errors, values=form
        )

    duplicates = duplicate_links(links)
    new_links = [
        link for position, link in enumerate(links) if position not in duplicates
    ]
    has_new_content = bool(new_links or container_name)
    decision = form.get("duplicates")

    def form_again(*errors: str) -> str:
        return render_template(
            "fragments/add_package_form.html",
            errors=errors,
            values=form,
            duplicates=list(duplicates.values()),
            has_new_content=has_new_content,
        )

    if duplicates and decision != "add" and not (decision == "skip" and has_new_content):
        return form_again()
    if decision == "skip":
        links = new_links

    if not name and not container_name:
        name = package_names.name_for(checked_file_name(links[0])) or ""
        if not name:
            return form_again(
                _("Enter a package name. The first link does not say how its file is called.")
            )

    if container and container_name:
        name = name or container_name
        links.insert(0, save_container(container, container_name))

    package_id = api.add_package(name, links, destination, decision != "add")
    if password:
        api.set_package_data(package_id, {"password": password})

    response = with_events(
        render_template("fragments/add_package_form.html", errors=[], values={}),
        closeDialog={"id": "add-package"},
        showToast={"message": _("Package added"), "level": "info"},
        packagesChanged=True,
    )
    response.headers["HX-Reswap"] = "outerHTML"
    return response


class Action(NamedTuple):
    perm: str
    run: Callable[..., None]
    message: str | None = None


def other_destination(destination: str) -> Destination:
    if DESTINATIONS[destination] is Destination.QUEUE:
        return Destination.COLLECTOR
    return Destination.QUEUE


def requested_ids(name: str) -> set[int]:
    values = flask.request.values.getlist(name)
    return {int(value) for value in values if value.isdecimal()}


def requested_position() -> int:
    position = flask.request.form.get("position", type=int)
    if position is None or position < 0:
        flask.abort(400)
    return position


def sorted_links(package: PackageData) -> list[FileData]:
    return sorted(package.links or [], key=attrgetter("order"))


def reverse_links(api: Api, package_id: int) -> None:
    try:
        links = sorted_links(api.get_package_data(package_id))
    except PackageDoesNotExists:
        return
    for position, link in enumerate(reversed(links)):
        api.order_file(link.fid, position)


def extract_package(api: Api, package_id: int) -> None:
    if not api.has_service("ExtractArchive", "extract_package"):
        flask.abort(404)
    api.service_call("ExtractArchive.extract_package", [package_id])


def move_to_library(api: Api, package_id: int) -> None:
    if not api.has_service("MediaLibrary", "move_package"):
        flask.abort(404)
    api.service_call("MediaLibrary.move_package", [package_id])


def delete_packages(api: Api, package_ids: list[int], destination: str) -> None:
    #: A delete waits for a running download with the lock every list needs
    api.stop_downloads(
        [
            download.fid
            for download in api.status_downloads()
            if download.package_id in package_ids
        ]
    )
    api.delete_packages(package_ids)


def delete_offline_links(api: Api, destination: str) -> None:
    load = api.get_queue_data if destination == "queue" else api.get_collector_data
    api.delete_files(
        [
            link.fid
            for package in load()
            for link in package.links or []
            if link.status == DownloadStatus.OFFLINE
        ]
    )


def resume_stopped_links(api: Api, destination: str) -> None:
    load = api.get_queue_data if destination == "queue" else api.get_collector_data
    api.restart_files(
        [
            link.fid
            for package in load()
            for link in package.links or []
            if link.status == DownloadStatus.ABORTED
        ]
    )


def stop_package(api: Api, package_id: int) -> None:
    #: The links that wait are stopped with the running ones, or they would start next
    api.stop_files([link.fid for link in api.get_package_data(package_id).links or []])


def resume_package(api: Api, package_id: int) -> None:
    links = api.get_package_data(package_id).links or []
    api.restart_files(
        [link.fid for link in links if link.status == DownloadStatus.ABORTED]
    )


def delete_links(api: Api, file_ids: list[int]) -> None:
    api.stop_downloads(file_ids)
    api.delete_files(file_ids)


LIST_ACTIONS = {
    "delete-finished": Action(
        "DELETE",
        lambda api, destination: api.delete_finished(),
        _l("Finished links removed"),
    ),
    "restart-failed": Action(
        "MODIFY",
        lambda api, destination: api.restart_failed(),
        _l("Failed links restarted"),
    ),
    "delete-offline": Action(
        "DELETE", delete_offline_links, _l("Offline links deleted")
    ),
    "resume-stopped": Action(
        "MODIFY", resume_stopped_links, _l("Stopped links resumed")
    ),
}

PACKAGE_ACTIONS = {
    "restart": Action(
        "MODIFY",
        lambda api, package_ids, destination: api.restart_packages(package_ids),
        _l("Restarted"),
    ),
    "recheck": Action(
        "MODIFY",
        lambda api, package_ids, destination: api.recheck_packages(package_ids),
        _l("Online check started"),
    ),
    "move": Action(
        "MODIFY",
        lambda api, package_ids, destination: api.move_packages(
            other_destination(destination), package_ids
        ),
        _l("Moved"),
    ),
    "delete": Action("DELETE", delete_packages, _l("Deleted")),
}

def move_online_links(api: Api, package_id: int) -> None:
    package = api.get_package_data(package_id)
    links = sorted(package.links or [], key=attrgetter("order"))
    online = [link for link in links if link.status == DownloadStatus.ONLINE]
    others = [link for link in links if link.status != DownloadStatus.ONLINE]
    if not others:
        api.move_packages(Destination.QUEUE, [package_id])
        return
    if not online:
        return

    queued = api.pyload.files.add_package(
        package.name, package.folder, Destination.QUEUE
    )
    api.set_package_data(queued, {"password": package.password})
    api.move_files([link.fid for link in online], queued)
    #: A moved link keeps its place in the order, which leaves gaps in both packages
    for moved in (online, others):
        for position, link in enumerate(moved):
            if link.order != position:
                api.order_file(link.fid, position)


SINGLE_PACKAGE_ACTIONS = {
    "move-online": Action(
        "MODIFY", move_online_links, _l("Online links moved to Downloads")
    ),
    "stop": Action("MODIFY", stop_package, _l("Stopped")),
    "resume": Action("MODIFY", resume_package, _l("Resumed")),
    "reverse": Action("MODIFY", reverse_links),
    "extract": Action("STATUS", extract_package, _l("Extraction started")),
    "library": Action("STATUS", move_to_library, _l("Move to the library started")),
    "order": Action(
        "MODIFY",
        lambda api, package_id: api.order_package(package_id, requested_position()),
    ),
}

LINK_ACTIONS = {
    "skip": Action(
        "MODIFY", lambda api, file_ids: api.skip_files(file_ids), _l("Skipped")
    ),
    "unskip": Action(
        "MODIFY", lambda api, file_ids: api.unskip_files(file_ids), _l("Unskipped")
    ),
    "stop": Action(
        "MODIFY", lambda api, file_ids: api.stop_files(file_ids), _l("Stopped")
    ),
    "restart": Action(
        "MODIFY", lambda api, file_ids: api.restart_files(file_ids), _l("Restarted")
    ),
    "delete": Action("DELETE", delete_links, _l("Deleted")),
}

SINGLE_LINK_ACTIONS = {
    "order": Action(
        "MODIFY", lambda api, file_id: api.order_file(file_id, requested_position())
    ),
}


def permitted_action(actions: Mapping[str, Action], name: str) -> Action:
    action = actions.get(name)
    if action is None:
        flask.abort(404)
    if not current_user.can(action.perm):
        flask.abort(403)
    return action


def perform(actions: Mapping[str, Action], name: str, *args: Any) -> str | None:
    action = permitted_action(actions, name)
    action.run(api, *args)
    return action.message


def requested_search() -> str:
    return flask.request.values.get("search", "").strip()


def matches(package: PackageData, search: str) -> bool:
    needle = search.casefold()
    return needle in package.name.casefold() or needle in package.folder.casefold()


IN_WORK = (
    DownloadStatus.DOWNLOADING,
    DownloadStatus.WAITING,
    DownloadStatus.STARTING,
    DownloadStatus.DECRYPTING,
    DownloadStatus.PROCESSING,
)
FAILED = (
    DownloadStatus.FAILED,
    DownloadStatus.OFFLINE,
    DownloadStatus.TEMPOFFLINE,
)
DONE = {DownloadStatus.FINISHED, DownloadStatus.SKIPPED}

PACKAGE_STATES: dict[str, Callable[[Set[int]], bool]] = {
    "active": lambda statuses: not statuses.isdisjoint(IN_WORK),
    "failed": lambda statuses: not statuses.isdisjoint(FAILED),
    "stopped": lambda statuses: DownloadStatus.ABORTED in statuses,
    "finished": lambda statuses: bool(statuses) and statuses <= DONE,
}


def requested_state() -> str:
    state = flask.request.values.get("state", "")
    return state if state in PACKAGE_STATES else ""


def link_status_counts() -> defaultdict[int, dict[int, int]]:
    counts: defaultdict[int, dict[int, int]] = defaultdict(dict)
    for package_id, status, count in api.pyload.db.get_link_status_counts():
        counts[package_id][status] = count
    return counts


def state_chips(counts: Mapping[int, int], collected: bool) -> list[tuple[int, int]]:
    shown: tuple[int, ...] = IN_WORK + FAILED + (DownloadStatus.ABORTED,)
    if counts.keys() <= DONE:
        shown += (DownloadStatus.FINISHED,)
    chips = [(status, counts[status]) for status in shown if status in counts]
    if collected:
        #: A collected link stays queued until its online check has an answer
        unknown = counts.get(DownloadStatus.QUEUED, 0) + counts.get(
            DownloadStatus.UNKNOWN, 0
        )
        chips = [
            (DownloadStatus.ONLINE, counts.get(DownloadStatus.ONLINE, 0)),
            *chips,
            (DownloadStatus.UNKNOWN, unknown),
        ]
    return [(status, count) for status, count in chips if count]


class PackageProgress(NamedTuple):
    size_done: int
    size_total: int
    speed: int
    time_left: str
    value: float
    maximum: float


def package_progress(
    package: PackageData, downloads: Sequence[DownloadInfo], unsized_links: Set[int]
) -> PackageProgress:
    """
    Counts bytes when every open link has a size and links otherwise: the sizes
    known so far would be loaded long before the package is done. The total size
    is 0 then.
    """
    loading = [
        download
        for download in downloads
        if download.status == DownloadStatus.DOWNLOADING
    ]
    size_done = (package.sizedone or 0) + sum(
        download.size * download.percent // 100 for download in loading
    )
    size_total = (package.sizetotal or 0) + sum(
        download.size for download in loading if download.fid in unsized_links
    )
    speed = sum(download.speed for download in loading)

    sized_while_loading = {download.fid for download in loading if download.size}
    if size_total and unsized_links <= sized_while_loading:
        time_left = (
            format.time((size_total - size_done) // speed, literally=False)
            if speed
            else ""
        )
        return PackageProgress(
            size_done, size_total, speed, time_left, size_done, size_total
        )

    links_done = (package.linksdone or 0) + sum(
        download.percent for download in loading
    ) / 100
    return PackageProgress(
        size_done, 0, speed, "", links_done, package.linkstotal or 0
    )


def natural(text: str) -> list[int | str]:
    #: "Part 10" comes after "Part 9"
    parts = re.split(r"(\d+)", text.casefold())
    return [int(part) if index % 2 else part for index, part in enumerate(parts)]


PACKAGE_SORT_KEYS: dict[str, Callable[[PackageData, PackageProgress], Any]] = {
    "name": lambda package, progress: natural(package.name),
    "size": lambda package, progress: package.sizetotal or 0,
    "progress": lambda package, progress: progress.value / progress.maximum,
}


def requested_sort(destination: str) -> str:
    """
    The order asked for, or else the one this list had last in the session. A
    leading "-" turns it around, and "" is the order the packages were given by hand.
    """
    remembered = f"sort_{destination}"
    sort = flask.request.values.get("sort", flask.session.get(remembered, ""))
    if sort.removeprefix("-") not in PACKAGE_SORT_KEYS:
        sort = ""
    if flask.session.get(remembered, "") != sort:
        flask.session[remembered] = sort
    return sort


def packages_progress(
    packages: Sequence[PackageData], downloads: Sequence[DownloadInfo]
) -> dict[int, PackageProgress]:
    unsized_links: defaultdict[int, set[int]] = defaultdict(set)
    for package_id, link_id in api.pyload.db.get_unsized_links():
        unsized_links[package_id].add(link_id)

    return {
        package.pid: package_progress(
            package,
            [download for download in downloads if download.package_id == package.pid],
            unsized_links[package.pid],
        )
        for package in packages
    }


def packages_context(
    destination: str,
    keep_selection: bool = True,
    deselected_links: Set[int] = frozenset(),
) -> dict[str, Any]:
    load = api.get_queue if destination == "queue" else api.get_collector
    all_packages = sorted(load(), key=attrgetter("order"))
    search = requested_search()
    state = requested_state()
    status_counts = link_status_counts()

    def is_in(state: str, package: PackageData) -> bool:
        return PACKAGE_STATES[state](status_counts[package.pid].keys())

    packages = [
        package
        for package in all_packages
        if matches(package, search) and (not state or is_in(state, package))
    ]
    package_ids = {package.pid for package in packages}

    expanded = requested_ids("expanded") ^ requested_ids("toggle")
    links = {
        package.pid: sorted_links(package)
        for package in api.get_packages_data(sorted(expanded & package_ids))
    }
    selected = requested_ids("selected") & package_ids if keep_selection else set()
    ids_out_of_sight = {package.pid for package in all_packages} - package_ids
    downloads = api.status_downloads()
    progress = packages_progress(packages, downloads)
    sort = requested_sort(destination)
    if sort:
        sort_key = PACKAGE_SORT_KEYS[sort.removeprefix("-")]
        #: Packages that are equal keep the order they were given by hand
        packages = sorted(
            packages,
            key=lambda package: sort_key(package, progress[package.pid]),
            reverse=sort.startswith("-"),
        )

    return {
        "packages": packages,
        "package_count": len(all_packages),
        "search": search,
        "state": state,
        "sort": sort,
        "state_counts": {
            name: sum(is_in(name, package) for package in all_packages)
            for name in PACKAGE_STATES
        },
        "offline_links": sum(
            status_counts[package.pid].get(DownloadStatus.OFFLINE, 0)
            for package in all_packages
        ),
        "stopped_links": sum(
            status_counts[package.pid].get(DownloadStatus.ABORTED, 0)
            for package in all_packages
        ),
        "destination": destination,
        "links": links,
        "progress": progress,
        "chips": {
            package.pid: state_chips(
                status_counts[package.pid], destination == "collector"
            )
            for package in packages
        },
        "partly_online": {
            package.pid
            for package in packages
            if 0
            < status_counts[package.pid].get(DownloadStatus.ONLINE, 0)
            < sum(status_counts[package.pid].values())
        },
        "status_names": api.pyload.files.status_msg,
        "downloads": {download.fid: download for download in downloads},
        "selected": selected,
        "selected_links": requested_ids("selected_links") - deselected_links,
        "expanded_out_of_sight": sorted(expanded & ids_out_of_sight),
    }


def render_packages(
    destination: str,
    keep_selection: bool = True,
    deselected_links: Set[int] = frozenset(),
) -> str:
    return render_template(
        "fragments/packages.html",
        **packages_context(destination, keep_selection, deselected_links),
    )


def packages_response(
    destination: str,
    message: str | None = None,
    keep_selection: bool = True,
    deselected_links: Set[int] = frozenset(),
) -> ResponseReturnValue:
    body = render_packages(destination, keep_selection, deselected_links)
    if message is None:
        return body
    return with_events(body, showToast={"message": str(message), "level": "info"})


@bp.route("/packages/<any(queue,collector):destination>", endpoint="packages")
@fragment("LIST")
def packages(destination: str) -> ResponseReturnValue:
    return not_modified_or(render_packages(destination))


@bp.route(
    "/packages/<any(queue,collector):destination>/<action>",
    methods=["POST"],
    endpoint="packages_action",
)
@fragment("LIST")
def packages_action(destination: str, action: str) -> ResponseReturnValue:
    if action in LIST_ACTIONS:
        message = perform(LIST_ACTIONS, action, destination)
        return packages_response(destination, message)

    package_ids = sorted(requested_ids("selected"))
    if not package_ids:
        permitted_action(PACKAGE_ACTIONS, action)
        return packages_response(destination, _("Select at least one package first."))

    message = perform(PACKAGE_ACTIONS, action, package_ids, destination)
    return packages_response(destination, message, keep_selection=False)


@bp.route(
    "/packages/<any(queue,collector):destination>/<int:package_id>/<action>",
    methods=["POST"],
    endpoint="package_action",
)
@fragment("LIST")
def package_action(destination: str, package_id: int, action: str) -> ResponseReturnValue:
    if action in SINGLE_PACKAGE_ACTIONS:
        message = perform(SINGLE_PACKAGE_ACTIONS, action, package_id)
    else:
        message = perform(PACKAGE_ACTIONS, action, [package_id], destination)
    return packages_response(destination, message)


@bp.route(
    "/packages/<any(queue,collector):destination>/files/<int:file_id>/<action>",
    methods=["POST"],
    endpoint="file_action",
)
@fragment("LIST")
def file_action(destination: str, file_id: int, action: str) -> ResponseReturnValue:
    if action in SINGLE_LINK_ACTIONS:
        perform(SINGLE_LINK_ACTIONS, action, file_id)
    else:
        perform(LINK_ACTIONS, action, [file_id])
    return packages_response(destination)


@bp.route(
    "/packages/<any(queue,collector):destination>/<int:package_id>/links/<action>",
    methods=["POST"],
    endpoint="links_action",
)
@fragment("LIST")
def links_action(destination: str, package_id: int, action: str) -> ResponseReturnValue:
    in_package = {
        link.fid
        for package in api.get_packages_data([package_id])
        for link in package.links or []
    }
    file_ids = sorted(requested_ids("selected_links") & in_package)
    if not file_ids:
        permitted_action(LINK_ACTIONS, action)
        return packages_response(destination, _("Select at least one link first."))

    message = perform(LINK_ACTIONS, action, file_ids)
    return packages_response(destination, message, deselected_links=in_package)


def render_edit_package_form(
    package_id: int, values: Mapping[str, str], errors: Sequence[str] = ()
) -> str:
    return render_template(
        "fragments/edit_package_form.html",
        package_id=package_id,
        values=values,
        errors=errors,
    )


@bp.route(
    "/packages/<int:package_id>/edit",
    methods=["GET", "POST"],
    endpoint="edit_package",
)
@fragment("MODIFY")
def edit_package(package_id: int) -> ResponseReturnValue:
    packages = api.get_packages_info(package_id)
    if not packages:
        flask.abort(404)

    if flask.request.method == "GET":
        package = packages[0]
        values = {
            "name": package.name,
            "folder": package.folder,
            "password": package.password,
        }
        return opening_dialog(
            render_edit_package_form(package_id, values), "edit-package"
        )

    form = flask.request.form
    name = form.get("name", "").strip()
    if not name:
        return render_edit_package_form(
            package_id, form, errors=[_("Enter a package name.")]
        )

    folder = form.get("folder", "").strip()
    api.set_package_data(
        package_id,
        {"name": name, "_folder": folder, "password": form.get("password", "")},
    )

    stored_folder = api.get_packages_info(package_id)[0].folder
    if stored_folder != folder:
        return with_events(
            render_edit_package_form(
                package_id,
                {**form, "folder": stored_folder},
                errors=[_("The folder had characters that cannot be used and was changed.")],
            ),
            packagesChanged=True,
        )

    return with_events(
        "",
        closeDialog={"id": "edit-package"},
        showToast={"message": _("Package saved"), "level": "info"},
        packagesChanged=True,
    )


def storage_folder() -> str:
    return api.get_config_value("general", "storage_folder")


@bp.route("/files/delete", methods=["POST"], endpoint="delete_file")
@fragment("DELETE")
@fragment("DOWNLOAD")
def delete_file() -> ResponseReturnValue:
    root = storage_folder()
    path = flask.request.form.get("path", "")
    toast = {"message": _("Deleted"), "level": "info"}
    try:
        file_browser.delete(root, path)
        log.info(f"User '{current_user.name}' deleted {path!r} in '{root}'")
    except file_browser.OutsideStorageFolder:
        flask.abort(403)
    except (FileNotFoundError, NotADirectoryError):
        pass
    except PermissionError:
        toast = {"message": _("pyLoad is not allowed to delete this."), "level": "error"}

    try:
        listing = file_browser.list_folder(root, file_browser.parent_of(path))
    except (FileNotFoundError, NotADirectoryError):
        flask.abort(404)
    except PermissionError:
        flask.abort(403)

    return with_events(
        render_template("fragments/files.html", listing=listing), showToast=toast
    )


CAPTCHA_DIALOG = {"id": "captcha"}


def waiting_captcha() -> CaptchaTask | None:
    task = api.get_captcha_task()
    return task if task.tid >= 0 else None


def captcha_response(closing_message: str | None = None) -> flask.Response:
    task = waiting_captcha()
    if task is None:
        events = {"closeDialog": CAPTCHA_DIALOG}
        if closing_message:
            events["showToast"] = {"message": str(closing_message), "level": "info"}
        return with_events("", **events)

    return opening_dialog(
        render_template("fragments/captcha.html", task=task), CAPTCHA_DIALOG["id"]
    )


@bp.route("/captcha", endpoint="captcha")
@fragment("STATUS")
def captcha() -> ResponseReturnValue:
    shown_task_id = flask.request.args.get("current", type=int)
    if shown_task_id is None:
        return captcha_response()

    if api.get_captcha_task_status(shown_task_id):
        return "", 204
    return captcha_response(_("The captcha is no longer waiting"))


@bp.route("/captcha", methods=["POST"], endpoint="solve_captcha")
@fragment("STATUS")
def solve_captcha() -> ResponseReturnValue:
    task_id = flask.request.form.get("task_id", type=int)
    if task_id is None:
        flask.abort(400)

    result = flask.request.form.get("result", "").strip()
    if not result:
        return captcha_response()

    api.set_captcha_result(task_id, result)
    return captcha_response(_("Captcha submitted"))
