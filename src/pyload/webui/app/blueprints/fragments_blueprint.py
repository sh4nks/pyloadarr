import os
import secrets
import time
from collections.abc import Callable, Mapping, Sequence, Set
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
from pyload.core.datatypes.data import CaptchaTask, FileData, PackageData
from pyload.core.datatypes.enums import Destination
from pyload.core.datatypes.exceptions import PackageDoesNotExists
from pyload.core.utils import fs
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
    return render_template(
        "fragments/downloads.html", downloads=api.status_downloads()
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


def overview() -> dict[str, Any]:
    return {
        "queue": totals_of(api.get_queue()),
        "collector": totals_of(api.get_collector()),
        "free_space": api.free_space() if current_user.can("STATUS") else None,
    }


@bp.route("/overview", endpoint="overview")
@fragment("LIST")
def overview_fragment() -> ResponseReturnValue:
    return not_modified_or(
        render_template("fragments/overview.html", overview=overview())
    )


@bp.route(
    "/downloads/<int:file_id>/abort",
    methods=["POST"],
    endpoint="abort_download",
)
@fragment("MODIFY")
def abort_download(file_id: int) -> ResponseReturnValue:
    api.stop_downloads([file_id])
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


def checked_file_name(link: str) -> str:
    #: The package gets the link a base64 encoded one stands for
    if api.has_service("Base64Links", "decode"):
        link = api.service_call("Base64Links.decode", [link])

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
    elif not errors and not name and not container_name:
        name = package_names.name_for(checked_file_name(links[0])) or ""
        if not name:
            errors.append(
                _("Enter a package name. The first link does not say how its file is called.")
            )
    if errors:
        return render_template(
            "fragments/add_package_form.html", errors=errors, values=form
        )

    if container and container_name:
        name = name or container_name
        links.insert(0, save_container(container, container_name))

    package_id = api.add_package(name, links, destination)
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


def delete_links(api: Api, file_ids: list[int]) -> None:
    api.stop_downloads(file_ids)
    api.delete_files(file_ids)


LIST_ACTIONS = {
    "delete-finished": Action(
        "DELETE", lambda api: api.delete_finished(), _l("Finished links removed")
    ),
    "restart-failed": Action(
        "MODIFY", lambda api: api.restart_failed(), _l("Failed links restarted")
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

SINGLE_PACKAGE_ACTIONS = {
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


def render_packages(
    destination: str,
    keep_selection: bool = True,
    deselected_links: Set[int] = frozenset(),
) -> str:
    load = api.get_queue if destination == "queue" else api.get_collector
    all_packages = sorted(load(), key=attrgetter("order"))
    search = requested_search()
    packages = [package for package in all_packages if matches(package, search)]
    package_ids = {package.pid for package in packages}

    expanded = requested_ids("expanded") ^ requested_ids("toggle")
    links = {
        package.pid: sorted_links(package)
        for package in api.get_packages_data(sorted(expanded & package_ids))
    }
    selected = requested_ids("selected") & package_ids if keep_selection else set()
    ids_out_of_sight = {package.pid for package in all_packages} - package_ids

    return render_template(
        "fragments/packages.html",
        packages=packages,
        package_count=len(all_packages),
        search=search,
        destination=destination,
        links=links,
        selected=selected,
        selected_links=requested_ids("selected_links") - deselected_links,
        expanded_out_of_sight=sorted(expanded & ids_out_of_sight),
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
        return packages_response(destination, perform(LIST_ACTIONS, action))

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
