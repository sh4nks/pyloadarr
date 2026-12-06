import os
import time
from datetime import datetime

import flask
from flask_babelplus import gettext as _

from pyload.core.api import Role
from pyload.core.utils import format

from ..helpers import get_permission, permlist, render_template, set_permission
from .fragments_blueprint import (
    fragment,
    opening_dialog,
    pyload_api,
    send_fresh_csrf_token,
    with_events,
)

bp = flask.Blueprint("settings_fragments", __name__)
bp.after_request(send_fresh_csrf_token)

SETTINGS_DIALOG = "settings-dialog"
SECTION_META_KEYS = ("desc", "outline")
PATH_KINDS = ("folder", "file")


def toast(message, level="info"):
    return {"message": str(message), "level": level}


def closing_dialog(message, **events):
    return with_events(
        "", closeDialog={"id": SETTINGS_DIALOG}, showToast=toast(message), **events
    )


def config_section(category, section):
    api = pyload_api()
    if category == "core":
        config = api.get_config_dict()
    else:
        config = api.get_plugin_config_dict()

    if section not in config:
        flask.abort(404)
    return config[section]


def section_options(section_data):
    return {
        name: option
        for name, option in section_data.items()
        if name not in SECTION_META_KEYS
    }


def render_config_section(category, section, rejected=()):
    section_data = config_section(category, section)
    return render_template(
        "fragments/config_section.html",
        category=category,
        section=section,
        description=section_data.get("desc", section),
        outline=section_data.get("outline"),
        options=section_options(section_data),
        rejected=rejected,
    )


@bp.route(
    "/fragments/settings/<any(core,plugin):category>/<section>",
    endpoint="config_section",
)
@fragment("SETTINGS")
def show_config_section(category, section):
    return render_config_section(category, section)


def submitted_option_value(option, name):
    if option["type"] == "bool":
        return name in flask.request.form
    return flask.request.form.get(name)


def is_stored_value(option, submitted):
    if str(submitted) == str(option["value"]):
        return True
    try:
        as_stored = pyload_api().pyload.config.cast(option["type"], submitted)
    except (TypeError, ValueError):
        return False
    return as_stored == option["value"]


@bp.route(
    "/fragments/settings/<any(core,plugin):category>/<section>",
    methods=["POST"],
    endpoint="save_config_section",
)
@fragment("SETTINGS")
def save_config_section(category, section):
    api = pyload_api()
    options = section_options(config_section(category, section))

    changed = {}
    for name, option in options.items():
        value = submitted_option_value(option, name)
        if value is not None and not is_stored_value(option, value):
            changed[name] = option["value"]
            api.set_config_value(section, name, value, category)

    saved_options = section_options(config_section(category, section))
    rejected = [
        name
        for name, previous_value in changed.items()
        if saved_options[name]["value"] == previous_value
    ]
    body = render_config_section(category, section, rejected)
    if rejected:
        return body
    return with_events(body, showToast=toast(_("Settings saved")))


def nearest_directory(path):
    path = os.path.abspath(os.path.expanduser(path))
    while not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def is_valid_unicode(name):
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return True


def directory_entries(directory, include_files):
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return []

    listed = []
    for entry in entries:
        if not is_valid_unicode(entry.name):
            continue
        try:
            is_directory = entry.is_dir()
        except OSError:
            continue
        if is_directory or include_files:
            listed.append(
                {"name": entry.name, "path": entry.path, "is_directory": is_directory}
            )
    return sorted(
        listed, key=lambda item: (not item["is_directory"], item["name"].lower())
    )


@bp.route("/fragments/paths", endpoint="paths")
@fragment("SETTINGS")
def paths():
    kind = flask.request.args.get("kind")
    if kind not in PATH_KINDS:
        flask.abort(400)

    start = flask.request.args.get("path") or pyload_api().get_config_value(
        "general", "storage_folder"
    )
    directory = nearest_directory(start)
    parent = os.path.dirname(directory)

    return opening_dialog(
        render_template(
            "fragments/path_chooser.html",
            kind=kind,
            directory=directory,
            parent=parent if parent != directory else None,
            entries=directory_entries(directory, include_files=kind == "file"),
        ),
        "path-chooser",
    )


def describe_traffic(traffic_left):
    if traffic_left is None:
        return _("not available")
    if traffic_left == -1:
        return _("unlimited")
    if traffic_left == 0:
        return _("drained")
    return format.size(traffic_left)


def describe_validity(valid_until):
    if valid_until == -1:
        return _("unlimited")
    if not valid_until:
        return _("not available")
    return time.strftime("%Y-%m-%d", time.localtime(valid_until))


def first_option(account, name, default):
    values = account.options.get(name) or [default]
    return values[0]


def editable_options(account):
    return {
        "time": first_option(account, "time", ""),
        "limit_dl": first_option(account, "limit_dl", "0"),
    }


def render_accounts(refresh=False):
    accounts = [
        {
            "type": account.type,
            "login": account.login,
            "valid": account.valid,
            "premium": account.premium,
            "traffic_left": describe_traffic(account.trafficleft),
            "valid_until": describe_validity(account.validuntil),
            **editable_options(account),
        }
        for account in pyload_api().get_accounts(refresh)
    ]
    accounts.sort(key=lambda account: (account["type"].lower(), account["login"]))
    return render_template("fragments/accounts.html", accounts=accounts)


@bp.route("/fragments/accounts", endpoint="accounts")
@fragment("ACCOUNTS")
def accounts():
    return render_accounts(refresh="refresh" in flask.request.args)


def render_account_form(values, errors=()):
    return render_template(
        "fragments/account_form.html",
        types=sorted(pyload_api().get_account_types(), key=str.lower),
        values=values,
        errors=errors,
    )


@bp.route("/fragments/accounts/new", endpoint="new_account")
@fragment("ACCOUNTS")
def new_account():
    return opening_dialog(render_account_form({}), SETTINGS_DIALOG)


@bp.route("/fragments/accounts", methods=["POST"], endpoint="add_account")
@fragment("ACCOUNTS")
def add_account():
    api = pyload_api()
    form = flask.request.form
    account_type = form.get("type", "")
    login = form.get("login", "").strip()

    errors = []
    if account_type not in api.get_account_types():
        errors.append(_("Choose the hoster for your account"))
    if not login:
        errors.append(_("Enter the login of the account."))
    if errors:
        return render_account_form(form, errors)

    api.update_account(account_type, login, form.get("password", ""))
    return closing_dialog(_("Account added"), accountsChanged=True)


def changed_options(stored, time_window, limit_dl):
    options = {}
    if time_window != stored["time"]:
        if not time_window:
            options["time"] = []
        elif "-" in time_window:
            options["time"] = [time_window]
    if limit_dl != stored["limit_dl"] and limit_dl.isdecimal():
        options["limit_dl"] = [limit_dl]
    return options


@bp.route("/fragments/accounts/update", methods=["POST"], endpoint="update_accounts")
@fragment("ACCOUNTS")
def update_accounts():
    api = pyload_api()
    form = flask.request.form
    columns = [
        form.getlist(name) for name in ("type", "login", "password", "time", "limit_dl")
    ]
    if len({len(column) for column in columns}) != 1:
        flask.abort(400)

    stored_options = {
        (account.type, account.login): editable_options(account)
        for account in api.get_accounts(False)
    }
    for account_type, login, password, time_window, limit_dl in zip(*columns):
        stored = stored_options.get((account_type, login))
        if stored is None:
            continue

        options = changed_options(stored, time_window.strip(), limit_dl.strip())
        if password or options:
            api.update_account(account_type, login, password or None, options)

    return with_events(render_accounts(), showToast=toast(_("Accounts saved")))


@bp.route("/fragments/accounts/delete", methods=["POST"], endpoint="delete_account")
@fragment("ACCOUNTS")
def delete_account():
    form = flask.request.form
    pyload_api().remove_account(
        form.get("delete_type", ""), form.get("delete_login", "")
    )
    return render_accounts()


def current_user_name():
    return flask.session.get("name")


def find_user(user_id):
    user = pyload_api().get_all_userdata().get(user_id)
    if user is None:
        flask.abort(404)
    return user


def render_users():
    users = [
        {
            "id": user.id,
            "name": user.name,
            "is_admin": user.role == Role.ADMIN,
            "is_current": user.name == current_user_name(),
            "perms": get_permission(user.permission),
        }
        for user in pyload_api().get_all_userdata().values()
    ]
    users.sort(key=lambda user: user["name"].lower())
    return render_template("fragments/users.html", users=users, permlist=permlist())


def submitted_permission():
    granted = flask.request.form.getlist("perms")
    return set_permission({name: True for name in granted})


@bp.route("/fragments/users", endpoint="users")
@fragment("ADMIN")
def users():
    return render_users()


def render_user_form(values, errors=()):
    return render_template(
        "fragments/user_form.html",
        values=values,
        granted=flask.request.form.getlist("perms"),
        permlist=permlist(),
        errors=errors,
    )


@bp.route("/fragments/users/new", endpoint="new_user")
@fragment("ADMIN")
def new_user():
    return opening_dialog(render_user_form({}), SETTINGS_DIALOG)


def password_errors(password, repeated_password):
    if not password:
        return [_("Enter a password.")]
    if password != repeated_password:
        return [_("Passwords did not match.")]
    return []


@bp.route("/fragments/users", methods=["POST"], endpoint="add_user")
@fragment("ADMIN")
def add_user():
    form = flask.request.form
    name = form.get("name", "").strip()
    password = form.get("password", "")

    errors = password_errors(password, form.get("password_repeat", ""))
    if not name:
        errors.insert(0, _("Username must be filled out"))
    if errors:
        return render_user_form(form, errors)

    role = Role.ADMIN if "admin" in form else Role.USER
    if not pyload_api().add_user(name, password, role, submitted_permission()):
        return render_user_form(form, [_("This user already exists.")])

    return closing_dialog(_("User added"), usersChanged=True)


@bp.route(
    "/fragments/users/<int:user_id>/permissions",
    methods=["POST"],
    endpoint="set_user_permissions",
)
@fragment("ADMIN")
def set_user_permissions(user_id):
    user = find_user(user_id)
    keeps_own_admin_role = user.name == current_user_name() and user.role == Role.ADMIN
    is_admin = "admin" in flask.request.form or keeps_own_admin_role
    role = Role.ADMIN if is_admin else Role.USER

    pyload_api().set_user_permission(user.name, submitted_permission(), role)
    return with_events(render_users(), showToast=toast(_("User saved")))


@bp.route(
    "/fragments/users/<int:user_id>/delete", methods=["POST"], endpoint="delete_user"
)
@fragment("ADMIN")
def delete_user(user_id):
    user = find_user(user_id)
    if user.name == current_user_name():
        flask.abort(403)

    pyload_api().remove_user(user.name)
    return render_users()


def render_password_form(user, errors=()):
    return render_template("fragments/password_form.html", user=user, errors=errors)


@bp.route(
    "/fragments/users/<int:user_id>/password",
    methods=["GET", "POST"],
    endpoint="change_password",
)
@fragment("ADMIN")
def change_password(user_id):
    user = find_user(user_id)
    if flask.request.method == "GET":
        return opening_dialog(render_password_form(user), SETTINGS_DIALOG)

    form = flask.request.form
    new_password = form.get("new_password", "")
    errors = password_errors(new_password, form.get("new_password_repeat", ""))
    if errors:
        return render_password_form(user, errors)

    changed = pyload_api().change_password(
        user.name, form.get("current_password", ""), new_password
    )
    if not changed:
        return render_password_form(user, [_("The current password is wrong.")])

    return closing_dialog(_("Password successfully changed"))


def to_server_time(milliseconds):
    try:
        return datetime.fromtimestamp(milliseconds / 1000).astimezone()
    except (OverflowError, OSError, ValueError):
        return None


def describe_timestamp(milliseconds, never):
    if not milliseconds:
        return {"text": never, "iso": None}
    moment = to_server_time(milliseconds)
    if moment is None:
        return {"text": _("Invalid date"), "iso": None}
    return {"text": moment.strftime("%Y-%m-%d %H:%M"), "iso": moment.isoformat()}


def render_apikeys(user, errors=(), new_key=None, values=None):
    keys = [
        {
            "id": key["id"],
            "name": key["name"],
            "created": describe_timestamp(key["created_at"], ""),
            "expires": describe_timestamp(key["expires_at"], _("Never")),
            "last_used": describe_timestamp(key["last_used"], _("Never")),
        }
        for key in pyload_api().get_apikeys(user.name).get("data", [])
    ]
    return render_template(
        "fragments/apikeys.html",
        user=user,
        keys=keys,
        errors=errors,
        new_key=new_key,
        values=values or {},
    )


@bp.route("/fragments/users/<int:user_id>/apikeys", endpoint="apikeys")
@fragment("ADMIN")
def apikeys(user_id):
    return opening_dialog(render_apikeys(find_user(user_id)), SETTINGS_DIALOG)


@bp.route(
    "/fragments/users/<int:user_id>/apikeys",
    methods=["POST"],
    endpoint="generate_apikey",
)
@fragment("ADMIN")
def generate_apikey(user_id):
    user = find_user(user_id)
    form = flask.request.form
    name = form.get("name", "").strip()
    if not name:
        return render_apikeys(user, [_("Enter a name for this API key.")], values=form)

    expires = form.get("expires", type=int) or 0
    if to_server_time(expires) is None:
        return render_apikeys(user, [_("Enter a valid expiry date.")], values=form)

    result = pyload_api().generate_apikey(
        user.name, form.get("password", ""), name, expires
    )
    if not result["success"]:
        return render_apikeys(user, [_("The password is wrong.")], values=form)

    return render_apikeys(user, new_key=result["data"]["key"])


@bp.route(
    "/fragments/users/<int:user_id>/apikeys/<int:key_id>/delete",
    methods=["POST"],
    endpoint="delete_apikey",
)
@fragment("ADMIN")
def delete_apikey(user_id, key_id):
    user = find_user(user_id)
    pyload_api().delete_apikey(user.name, key_id)
    return render_apikeys(user)
