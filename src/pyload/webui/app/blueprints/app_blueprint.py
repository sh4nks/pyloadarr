import datetime
import os
import re
import sys
from logging import getLogger

import flask
from flask.typing import ResponseReturnValue
from flask_babelplus import gettext as _

from pyload import APPID, PKGDIR
from pyload.core.utils import format, fs

from .. import file_browser
from ..auth import (
    TooManyFailedLogins,
    current_user,
    get_redirect_url,
    login_required,
    login_user,
    logout_user,
    throttled_check_auth,
)
from ..extensions import api
from ..helpers import (
    get_client_ip,
    render_base,
    render_template,
    static_file_url,
)
from .fragments_blueprint import overview, packages_context, recent_activity
from .settings_fragments_blueprint import password_errors

PASSWORD_SETUP_USER = "password_setup_user"

_RE_LOGLINE = re.compile(r"\[([\d\-]+) ([\d:]+)\] +([A-Z]+) +(.+?) (.*)")

bp = flask.Blueprint("app", __name__)
log = getLogger(APPID)


@bp.route("/favicon.ico", endpoint="favicon")
def favicon() -> ResponseReturnValue:
    location = static_file_url("img/favicon.ico")
    return flask.redirect(location)


@bp.route("/robots.txt", endpoint="robots")
def robots() -> ResponseReturnValue:
    return flask.Response("User-agent: *\nDisallow: /", mimetype="text/plain")


@bp.route("/manifest.json", endpoint="manifest")
def manifest() -> ResponseReturnValue:
    return flask.Response(render_template("manifest.json"), mimetype="application/manifest+json")


@bp.route("/sw.js", endpoint="service_worker")
def service_worker() -> ResponseReturnValue:
    script = render_template("sw.js", version=api.get_server_version())
    return flask.Response(script, mimetype="text/javascript")


@bp.route("/offline", endpoint="offline")
def offline() -> ResponseReturnValue:
    return render_template("offline.html")


def is_default_login(user: str, password: str) -> bool:
    core = api.pyload
    return (user, password) == (core.DEFAULT_USERNAME, core.DEFAULT_PASSWORD)


@bp.route("/login", methods=["GET", "POST"], endpoint="login")
def login() -> ResponseReturnValue:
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
            logout_user()
            flask.session[PASSWORD_SETUP_USER] = user
            flask.current_app.session_interface.regenerate(flask.session)  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
            log.info(f"User '{sanitized_user}' has to replace the default password [CLIENT: {client_ip}]")
            return flask.redirect(flask.url_for("app.set_password"))

        login_user(user_info["id"])
        log.info(f"User '{sanitized_user}' successfully logged in using Web Client [CLIENT: {client_ip}]")
        flask.flash(_("Logged in successfully"))

    if current_user.is_authenticated:
        return flask.redirect(next_url)

    if api.get_config_value("webui", "autologin"):
        user_ids = list(api.get_all_userdata())
        if len(user_ids) == 1:  # TODO: check if localhost
            login_user(user_ids[0])
            return flask.redirect(next_url)

    return render_template("login.html")


@bp.route("/set-password", methods=["GET", "POST"], endpoint="set_password")
def set_password() -> ResponseReturnValue:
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

    logout_user()
    if not api.change_password(user, default_password, new_password):
        return flask.redirect(flask.url_for("app.login"))

    login_user(api.check_auth(user, new_password)["id"])
    log.info(f"User '{user}' replaced the default password [CLIENT: {get_client_ip()}]")
    flask.flash(_("Password successfully changed"))
    return flask.redirect(flask.url_for("app.dashboard"))


@bp.route("/logout", methods=["POST"], endpoint="logout")
def logout() -> ResponseReturnValue:
    if current_user.is_authenticated:
        log.info(f"User '{current_user.name}' logged out")
    logout_user()
    return render_template("logout.html")


@bp.route("/", endpoint="index")
@bp.route("/dashboard", endpoint="dashboard")
@login_required("LIST")
def dashboard() -> ResponseReturnValue:
    return render_template(
        "dashboard.html",
        downloads=api.status_downloads(),
        overview=overview(),
        activity=recent_activity(),
    )


@bp.route("/queue", endpoint="queue")
@login_required("LIST")
def queue() -> ResponseReturnValue:
    return render_template("packages.html", **packages_context("queue"))


@bp.route("/collector", endpoint="collector")
@login_required("LIST")
def collector() -> ResponseReturnValue:
    return render_template("packages.html", **packages_context("collector"))


@bp.route("/files", endpoint="files")
@login_required("DOWNLOAD")
def files() -> ResponseReturnValue:
    root = api.get_config_value("general", "storage_folder")
    if not os.path.isdir(root):
        messages = ["Download directory not found."]
        return render_base(messages)

    try:
        listing = file_browser.list_folder(root, flask.request.args.get("path", ""))
    except file_browser.OutsideStorageFolder:
        log.warning(f"Path traversal attempt blocked: {flask.request.args.get('path')!r}")
        flask.abort(403)
    except (FileNotFoundError, NotADirectoryError):
        flask.abort(404)
    except PermissionError:
        return render_base([_("pyLoad is not allowed to read this folder.")]), 403

    return render_template("files.html", listing=listing, free_space=format.size(fs.free_space(root)))


@bp.route("/files/get/<path:path>", endpoint="get_file")
@login_required("DOWNLOAD")
def get_file(path: str) -> ResponseReturnValue:
    storage_folder = api.get_config_value("general", "storage_folder")
    if not fs.is_within_directory(storage_folder, os.path.join(storage_folder, path)):
        flask.abort(404)
    return flask.send_from_directory(storage_folder, path, as_attachment=True)


def grouped_by_plugin_type(
    sections: list[tuple[str, str]],
) -> list[tuple[str, list[tuple[str, str]]]]:
    plugins = api.pyload.plugin_manager.plugins
    types = {
        "addon": _("Addons"),
        "downloader": _("Downloaders"),
        "decrypter": _("Decrypters"),
        "container": _("Containers"),
        "account": _("Accounts"),
        "anticaptcha": _("Captcha services"),
        "extractor": _("Extractors"),
    }
    other = _("Other")
    groups: dict[str, list[tuple[str, str]]] = {
        label: [] for label in [*types.values(), other]
    }
    for name, description in sections:
        #: plugins of one name share a section, which is listed with the first type
        label = next(
            (label for kind, label in types.items() if name in plugins[kind]), other
        )
        groups[label].append((name, description))

    return [(label, entries) for label, entries in groups.items() if entries]


@bp.route("/settings", endpoint="settings")
@login_required("SETTINGS")
def settings() -> ResponseReturnValue:
    conf = api.get_config()
    plugin = api.get_plugin_config()

    conf_menu = [(entry, conf[entry].description) for entry in sorted(conf)]
    plugin_menu = [(entry, plugin[entry].description) for entry in sorted(plugin)]

    return render_template(
        "settings.html",
        conf={"plugin": grouped_by_plugin_type(plugin_menu), "general": conf_menu},
    )


@bp.route("/account", endpoint="account")
@login_required("ANY")
def account() -> ResponseReturnValue:
    return render_template("account.html")


@bp.route("/logs", methods=["GET", "POST"], endpoint="logs")
@bp.route("/logs/<int:start_line>", methods=["GET", "POST"], endpoint="logs")
@login_required("LOGS")
def logs(start_line: int = -1) -> ResponseReturnValue:
    s = flask.session
    per_page = s.get("perpage", 34)
    newest_first = s.get("reversed", False)

    warning = ""
    conf = api.get_config_value("log", "filelog")
    if not conf:
        warning = "Warning: File log is disabled, see settings page."

    per_page_selection = ((20, 20), (34, 34), (40, 40), (100, 100), (0, "all"))
    fro = None

    if flask.request.method == "POST":
        try:
            from_form = flask.request.form["from"]
            jump_time = datetime.datetime.fromisoformat(from_form)
            fro = jump_time.astimezone().replace(tzinfo=None) if jump_time.tzinfo else jump_time
        except (KeyError, ValueError):
            pass

        per_page = flask.request.form.get("perpage", 34, type=int)
        if per_page not in dict(per_page_selection):
            per_page = 34
        s["perpage"] = per_page

        newest_first = bool(flask.request.form.get("reversed", False))
        s["reversed"] = newest_first

    log_entries = api.get_log()
    if not per_page:
        start_line = 0

    if start_line < 1 or start_line > len(log_entries):
        start_line = (
            1 if len(log_entries) - per_page + 1 < 1 or per_page == 0 else len(log_entries) - per_page + 1
        )

    if fro is not None:  #: we will search for datetime.datetime
        start_line = -1

    data = []
    inpage_counter = 0
    for counter, logline in enumerate(log_entries, start=1):
        if counter >= start_line:
            match = _RE_LOGLINE.match(logline)
            if match:
                date, time, level, source, message = match.groups()
                dtime = datetime.datetime.strptime(
                    date + " " + time, "%Y-%m-%d %H:%M:%S"
                )
                message = message.strip()
            else:
                dtime = None
                date = "?"
                time = " "
                level = "?"
                source = "?"
                message = logline
            if start_line == -1 and fro is not None and dtime is not None and fro <= dtime:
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

    if newest_first:
        data.reverse()

    context = {
        "warning": warning,
        "log": data,
        "from": fro.strftime("%Y-%m-%d %H:%M:%S"),
        "reversed": newest_first,
        "perpage": per_page,
        "perpage_p": sorted(per_page_selection),
        "iprev": max(start_line - per_page, 1),
        "inext": (start_line + per_page) if start_line + per_page <= len(log_entries) else start_line,
    }
    return render_template("logs.html", **context)


@bp.route("/info", endpoint="info")
@login_required("STATUS")
def info() -> ResponseReturnValue:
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
