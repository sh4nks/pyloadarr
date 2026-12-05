import json
import os
from functools import wraps

import flask
from flask_babel import gettext as _
from werkzeug.utils import secure_filename

from pyload.core.datatypes.enums import Destination
from pyload.core.utils import fs

from ..helpers import (
    clear_session,
    is_authenticated,
    parse_permissions,
    render_template,
)

bp = flask.Blueprint("fragments", __name__)

SERVER_ACTIONS = {
    "pause": ("pause_server", "STATUS"),
    "resume": ("unpause_server", "STATUS"),
    "stop": ("stop_all_downloads", "MODIFY"),
    "toggle-reconnect": ("toggle_reconnect", "STATUS"),
    "toggle-proxy": ("toggle_proxy", "STATUS"),
}

DESTINATIONS = {"queue": Destination.QUEUE, "collector": Destination.COLLECTOR}


def has_permission(perm):
    return bool(parse_permissions(flask.session).get(perm))


def fragment(perm):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            session = flask.session
            if not is_authenticated(session):
                clear_session(session)
                response = flask.Response(status=401)
                response.headers["HX-Redirect"] = flask.url_for("app.login")
                return response

            if not has_permission(perm):
                return "Forbidden", 403

            return func(*args, **kwargs)

        return wrapper

    return decorator


def with_events(body, **events):
    response = flask.make_response(body)
    response.headers["HX-Trigger"] = json.dumps(events)
    return response


def pyload_api():
    return flask.current_app.config["PYLOAD_API"]


def render_downloads():
    return render_template(
        "fragments/downloads.html", downloads=pyload_api().status_downloads()
    )


@bp.route("/fragments/status", endpoint="status")
@fragment("LIST")
def status():
    return render_template("fragments/status.html")


@bp.route("/fragments/server/<action>", methods=["POST"], endpoint="server_action")
@fragment("LIST")
def server_action(action):
    if action not in SERVER_ACTIONS:
        flask.abort(404)

    method_name, perm = SERVER_ACTIONS[action]
    if not has_permission(perm):
        return "Forbidden", 403

    getattr(pyload_api(), method_name)()
    return render_template("fragments/status.html")


@bp.route("/fragments/downloads", endpoint="downloads")
@fragment("LIST")
def downloads():
    return render_downloads()


@bp.route(
    "/fragments/downloads/<int:file_id>/abort",
    methods=["POST"],
    endpoint="abort_download",
)
@fragment("MODIFY")
def abort_download(file_id):
    pyload_api().stop_downloads([file_id])
    return render_downloads()


def save_container(file):
    upload_path = os.path.join(pyload_api().get_cachedir(), "upload")
    os.makedirs(upload_path, exist_ok=True)
    file_path = fs.safejoin(upload_path, secure_filename(file.filename))
    file.save(file_path)
    return file_path


@bp.route("/fragments/packages", methods=["POST"], endpoint="add_package")
@fragment("ADD")
def add_package():
    form = flask.request.form
    name = form.get("name", "").strip()
    links = [
        link.strip() for link in form.get("links", "").splitlines() if link.strip()
    ]
    password = form.get("password", "").strip()
    destination = DESTINATIONS.get(form.get("destination"), Destination.QUEUE)
    container = flask.request.files.get("container")
    has_container = bool(container and container.filename)

    errors = []
    if not links and not has_container:
        errors.append(_("Add at least one link or a container file."))
    if not name and not has_container:
        errors.append(_("Enter a package name."))
    if errors:
        return render_template(
            "fragments/add_package_form.html", errors=errors, values=form
        )

    if has_container:
        name = name or container.filename
        links.insert(0, save_container(container))

    api = pyload_api()
    package_id = api.add_package(name, links, destination)
    if password:
        api.set_package_data(package_id, {"password": password})

    return with_events(
        render_template("fragments/add_package_form.html", errors=[], values={}),
        closeDialog={"id": "add-package"},
        showToast={"message": _("Package added"), "level": "info"},
    )
