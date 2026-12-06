import datetime
import os
import re
import sys
from logging import getLogger
from urllib.parse import unquote

import flask
from flask_babelplus import gettext as _

from pyload import APPID, PKGDIR
from pyload.core.utils import format, fs

from ..helpers import (
    clear_session,
    get_client_ip,
    get_redirect_url,
    is_authenticated,
    login_required,
    render_base,
    render_template,
    set_session,
    static_file_url,
)
from ..login_throttle import TooManyFailedLogins, throttled_check_auth
from .settings_fragments_blueprint import password_errors

PASSWORD_SETUP_USER = "password_setup_user"

_RE_LOGLINE = re.compile(r"\[([\d\-]+) ([\d:]+)\] +([A-Z]+) +(.+?) (.*)")

bp = flask.Blueprint("app", __name__)
log = getLogger(APPID)


@bp.route("/favicon.ico", endpoint="favicon")
def favicon():
    location = static_file_url("img/favicon.ico")
    return flask.redirect(location)


@bp.route("/robots.txt", endpoint="robots")
def robots():
    return "User-agent: *\nDisallow: /"


@bp.route("/manifest.json", endpoint="manifest")
def manifest():
    return flask.Response(render_template("manifest.json"), mimetype="application/manifest+json")


def is_default_login(user, password):
    core = flask.current_app.config["PYLOAD_API"].pyload
    return (user, password) == (core.DEFAULT_USERNAME, core.DEFAULT_PASSWORD)


# TODO: Rewrite login route using flask-login
@bp.route("/login", methods=["GET", "POST"], endpoint="login")
def login():
    api = flask.current_app.config["PYLOAD_API"]

    next_url = get_redirect_url(fallback="app.dashboard")

    if flask.request.method == "POST":
        user = flask.request.form["username"]
        password = flask.request.form["password"]
        client_ip = get_client_ip()
        sanitized_user = user.replace("\n", "\\n").replace("\r", "\\r")

        try:
            user_info = throttled_check_auth(user, password)
        except TooManyFailedLogins as exc:
            response = flask.make_response(render_template("login.html", locked_out=True), 429)
            response.headers["Retry-After"] = str(exc.retry_after)
            return response

        if not user_info:
            log.error(f"Login failed for user '{sanitized_user}' using Web Client [CLIENT: {client_ip}]")
            return render_template("login.html", errors=True)

        if is_default_login(user, password):
            clear_session()
            flask.session[PASSWORD_SETUP_USER] = user
            flask.current_app.session_interface.regenerate(flask.session)
            log.info(f"User '{sanitized_user}' has to replace the default password [CLIENT: {client_ip}]")
            return flask.redirect(flask.url_for("app.set_password"))

        flask.session.pop(PASSWORD_SETUP_USER, None)
        set_session(user_info)
        flask.current_app.session_interface.regenerate(flask.session)
        log.info(f"User '{sanitized_user}' successfully logged in using Web Client [CLIENT: {client_ip}]")
        flask.flash("Logged in successfully")

    if is_authenticated():
        return flask.redirect(next_url)

    if api.get_config_value("webui", "autologin"):
        allusers = api.get_all_userdata()
        if len(allusers) == 1:  # TODO: check if localhost
            userdata = list(allusers.values())[0]
            set_session(userdata.model_dump())
            # NOTE: Double-check authentication here because if session[name] is empty,
            #       next login_required redirects here again and all loop out.
            if is_authenticated():
                return flask.redirect(next_url)

    return render_template("login.html")


@bp.route("/set-password", methods=["GET", "POST"], endpoint="set_password")
def set_password():
    api = flask.current_app.config["PYLOAD_API"]
    user = flask.session.get(PASSWORD_SETUP_USER)
    if not user:
        return flask.redirect(flask.url_for("app.login"))

    if flask.request.method == "GET":
        return render_template("set_password.html")

    default_password = api.pyload.DEFAULT_PASSWORD
    new_password = flask.request.form.get("new_password", "")
    errors = password_errors(new_password, flask.request.form.get("new_password_repeat", ""))
    if not errors and new_password == default_password:
        errors = [_("Choose a password other than the default one.")]
    if errors:
        return render_template("set_password.html", errors=errors)

    clear_session()
    if not api.change_password(user, default_password, new_password):
        return flask.redirect(flask.url_for("app.login"))

    set_session(api.check_auth(user, new_password))
    flask.current_app.session_interface.regenerate(flask.session)
    log.info(f"User '{user}' replaced the default password [CLIENT: {get_client_ip()}]")
    flask.flash(_("Password successfully changed"))
    return flask.redirect(flask.url_for("app.dashboard"))


@bp.route("/logout", endpoint="logout")
def logout():
    s = flask.session
    user = s.get("name")
    clear_session(s)
    if user:
        log.info(f"User '{user}' logged out")
    return render_template("logout.html")


@bp.route("/", endpoint="index")
@bp.route("/home", endpoint="home")
@bp.route("/dashboard", endpoint="dashboard")
@login_required("LIST")
def dashboard():
    api = flask.current_app.config["PYLOAD_API"]
    links = api.status_downloads()

    for link in links:
        if link.status == 12:
            current_size = link.size - link.bleft
            formatted_speed = format.speed(link.speed)
            link.info = f"{current_size} KiB @ {formatted_speed}"

    return render_template("dashboard.html", res=links)


@bp.route("/queue", endpoint="queue")
@login_required("LIST")
def queue():
    api = flask.current_app.config["PYLOAD_API"]
    queue = api.get_queue()
    queue.sort(key=lambda x: x.order)

    return render_template("packages.html", content=queue, target=1)


@bp.route("/collector", endpoint="collector")
@login_required("LIST")
def collector():
    api = flask.current_app.config["PYLOAD_API"]
    queue = api.get_collector()
    queue.sort(key=lambda x: x.order)

    return render_template("packages.html", content=queue, target=0)


@bp.route("/files", endpoint="files")
@login_required("DOWNLOAD")
def files():
    def decode_name(filename):
        try:
            return filename.decode("utf-8")
        except UnicodeDecodeError:
            return filename.decode("iso-8859-1")

    api = flask.current_app.config["PYLOAD_API"]
    root = os.fsencode(api.get_config_value("general", "storage_folder"))

    if not os.path.isdir(root):
        messages = ["Download directory not found."]
        return render_base(messages)
    data = {"folder": [], "files": []}

    try:
        for entry in sorted(os.listdir(root)):
            try:
                if os.path.isdir(os.path.join(root, entry)):
                    folder = {"name": decode_name(entry), "path": decode_name(entry), "files": []}
                    try:
                        files = os.listdir(os.path.join(root, entry))
                        for file in sorted(files):
                            if os.path.isfile(os.path.join(root, entry, file)):
                                folder["files"].append(decode_name(file))

                    except OSError as exc:
                        log.debug("Failed to list files in folder '%s': %s", decode_name(entry), exc)

                    data["folder"].append(folder)

                elif os.path.isfile(os.path.join(root, entry)):
                    data["files"].append(decode_name(entry))

            except OSError as exc:
                log.debug("Failed to access entry '%s': %s", decode_name(entry), exc)

    except OSError as exc:
        log.debug("Failed to list download directory '{}': {}".format(os.fsdecode(root), exc))

    return render_template("files.html", files=data)


@bp.route("/files/get/<path:path>", endpoint="get_file")
@login_required("DOWNLOAD")
def get_file(path):
    api = flask.current_app.config["PYLOAD_API"]
    try:
        storage_folder = api.get_config_value("general", "storage_folder")
        full_path = fs.safejoin(*[storage_folder] + unquote(path).split("/"))
        if not os.path.isfile(full_path):
            flask.abort(404)

        return flask.send_file(
            full_path,
            as_attachment=True,
            download_name=os.path.basename(full_path)
        )
    except ValueError:
        log.warning(f"Path traversal attempt blocked: {path}")
        flask.abort(403)

@bp.route("/settings", endpoint="settings")
@login_required("SETTINGS")
def settings():
    api = flask.current_app.config["PYLOAD_API"]
    conf = api.get_config()
    plugin = api.get_plugin_config()

    conf_menu = [(entry, conf[entry].description) for entry in sorted(conf)]
    plugin_menu = [(entry, plugin[entry].description) for entry in sorted(plugin)]

    return render_template("settings.html", conf={"plugin": plugin_menu, "general": conf_menu})


@bp.route("/logs", methods=["GET", "POST"], endpoint="logs")
@bp.route("/logs/<int:start_line>", methods=["GET", "POST"], endpoint="logs")
@login_required("LOGS")
def logs(start_line=-1):
    s = flask.session
    api = flask.current_app.config["PYLOAD_API"]

    per_page = s.get("perpage", 34)
    reversed = s.get("reversed", False)

    warning = ""
    conf = api.get_config_value("log", "filelog")
    if not conf:
        warning = "Warning: File log is disabled, see settings page."

    per_page_selection = ((20, 20), (34, 34), (40, 40), (100, 100), (0, "all"))
    fro = None

    if flask.request.method == "POST":
        try:
            from_form = flask.request.form["from"]
            fro = datetime.datetime.fromisoformat(from_form)
        except Exception:
            pass

        per_page = int(flask.request.form.get("perpage", 34))
        s["perpage"] = per_page

        reversed = bool(flask.request.form.get("reversed", False))
        s["reversed"] = reversed

        # s.modified = True

    log_entries = api.get_log()
    if not per_page:
        start_line = 0

    if start_line < 1 or start_line > len(log_entries):
        start_line = (
            1 if len(log_entries) - per_page + 1 < 1 or per_page == 0 else len(log_entries) - per_page + 1
        )

    if isinstance(fro, datetime.datetime):  #: we will search for datetime.datetime
        start_line = -1

    data = []
    inpage_counter = 0
    for counter, logline in enumerate(log_entries, start=1):
        if counter >= start_line:
            try:
                date, time, level, source, message = _RE_LOGLINE.match(logline).groups()
                dtime = datetime.datetime.strptime(
                    date + " " + time, "%Y-%m-%d %H:%M:%S"
                )
                message = message.strip()
            except (AttributeError, IndexError):
                dtime = None
                date = "?"
                time = " "
                level = "?"
                source = "?"
                message = logline
            if start_line == -1 and dtime is not None and fro <= dtime:
                start_line = counter  #: found our datetime.datetime

            if start_line >= 0:
                data.append(
                    {
                        "line": counter,
                        "date": date + " " + time,
                        "level": level,
                        "source": source,
                        "message": message.rstrip('\n'),
                    }
                )
                inpage_counter += 1
                if (
                    fro is None and dtime is not None
                ):  #: if fro not set, set it to first showed line
                    fro = dtime
            if inpage_counter >= per_page > 0:
                break

    jumped_past_the_last_line = start_line == -1
    if jumped_past_the_last_line:
        start_line = len(log_entries) + 1

    if fro is None:  #: still not set, empty log?
        fro = datetime.datetime.now()

    if reversed:
        data.reverse()

    context = {
        "warning": warning,
        "log": data,
        "from": fro.strftime("%Y-%m-%d %H:%M:%S"),
        "reversed": reversed,
        "perpage": per_page,
        "perpage_p": sorted(per_page_selection),
        "iprev": max(start_line - per_page, 1),
        "inext": (start_line + per_page) if start_line + per_page <= len(log_entries) else start_line,
    }
    return render_template("logs.html", **context)


@bp.route("/info", endpoint="info")
@login_required("STATUS")
def info():
    api = flask.current_app.config["PYLOAD_API"]
    conf = api.get_config_dict()
    extra = os.uname() if hasattr(os, "uname") else tuple()

    context = {
        "python": sys.version,
        "os": " ".join((os.name, sys.platform) + extra),
        "version": api.get_server_version(),
        "folder": PKGDIR,
        "config_folder": api.get_userdir(),
        "download": conf["general"]["storage_folder"]["value"],
        "freespace": format.size(api.free_space()),
        "webif": conf["webui"]["port"]["value"],
        "language": conf["general"]["language"]["value"],
    }
    return render_template("info.html", **context)
