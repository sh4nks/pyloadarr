from ast import literal_eval
from functools import wraps
from itertools import chain
from logging import getLogger
from typing import Any
from urllib.parse import unquote

import flask
from flask.json import jsonify
from werkzeug.exceptions import RequestEntityTooLarge

from pyload import APPID
from pyload.core.api import Role

from ..api_docs.openapi_specification_generator import OpenAPISpecificationGenerator
from ..auth import (
    TooManyFailedLogins,
    api_login_required,
    current_user,
    rate_limit,
    throttled_check_auth,
)
from ..extensions import api, csrf

bp = flask.Blueprint("api", __name__)
log = getLogger(APPID)


# accepting positional arguments, as well as kwargs via post and get
@bp.route("/api/<func>", methods=["GET", "POST"], endpoint="rpc")
@bp.route("/api/<func>/<args>", methods=["GET", "POST"], endpoint="rpc")
@rate_limit(count=100, period=60)  #: 100/minute
@api_login_required
def rpc(func, args=""):
    if func.startswith("_"):
        return jsonify({'error': "Forbidden"}), 403

    # Enforce HTTP method for the API method
    expected = api._required_http_method_for_api(func)
    if expected is None:
        return jsonify({'error': "Not Found"}), 404

    actual = flask.request.method
    if actual != expected:
        err_message = f"Method not allowed in API {func}(): Expected {expected}, got {actual}"
        log.error(err_message)
        return jsonify({'error': err_message}), 405

    # Check permissions
    if not api.is_authorized(func, {"role": current_user.role, "permission": current_user.permission}):
        log.error(f"API access denied for function '{func}'")
        return jsonify({'error': "Access denied"}), 401

    # get path parameters
    args = args.split(",")
    if len(args) == 1 and not args[0]:
        args = []

    try:
        # get query parameters
        kwargs = {}
        for x, y in chain(flask.request.args.items(), flask.request.form.items()):
            kwargs[x] = unquote(y)

        if flask.request.mimetype == "application/json":
            # get JSON request body
            json_request_body = flask.request.get_json()
            response = jsonify(getattr(api, func)(**json_request_body))
        elif flask.request.mimetype == "multipart/form-data":
            # get uploaded file - currently only single file upload possible
            name, file = next(iter(flask.request.files.items()))
            max_upload_size = flask.current_app.config.get("MAX_CONTENT_LENGTH")
            if max_upload_size is None:
                max_upload_size = 16 * 1024 * 1024  #: 16 Megabytes
            file_data = file.read(max_upload_size + 1)
            if len(file_data) > max_upload_size:
                raise RequestEntityTooLarge()

            response = jsonify(getattr(api, func)(
                **{x: _parse_parameter(y) for x, y in kwargs.items()},
                **{name: file_data}
            ))
        else:
            response = jsonify(getattr(api, func)(
                *[_parse_parameter(x) for x in args],
                **{x: _parse_parameter(y) for x, y in kwargs.items()},
            ))
    except RequestEntityTooLarge:
        return jsonify({"error": "Request body too large"}), 413
    except Exception:
        flask.current_app.logger.error(f"API error in '{func}'",
            exc_info=api.pyload.debug > 1,
            stack_info=api.pyload.debug > 2
        )

        response = jsonify({"error": "Internal server error"}), 500

    return response


def _parse_parameter(param: str) -> Any:
    if param == "true":
        return True
    elif param == "false":
        return False
    else:
        try:
            return literal_eval(param)
        except (ValueError, SyntaxError):
            # this is required to allow string parameters without extra quotes
            return literal_eval("\"" + param + "\"")


def too_many_failed_logins(exc):
    return "Too many failed logins", 429, {"Retry-After": str(exc.retry_after)}


def admin_required(func):
    """
    Lets an admin in, signed in to the web interface or sending HTTP basic auth.
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        basic_auth = flask.request.authorization

        if basic_auth:
            try:
                user_info = throttled_check_auth(basic_auth.username, basic_auth.password)
            except TooManyFailedLogins as exc:
                return too_many_failed_logins(exc)
            if not user_info:
                return "Forbidden", 403
            is_admin = user_info["role"] == Role.ADMIN
        elif not current_user.is_authenticated:
            return "Authentication required", 401, {'WWW-Authenticate': 'Basic realm="Login Required"'}
        else:
            is_admin = current_user.is_admin

        if not is_admin:
            return "Forbidden", 403

        return func(*args, **kwargs)

    return wrapper


@bp.route("/api/openapi.json", methods=["GET"])
@admin_required
def api_docs():
    """Return OpenAPI specification JSON"""
    return OpenAPISpecificationGenerator(api=api).generate_openapi_json()


@bp.route("/api", methods=["GET"], strict_slashes=False)
@admin_required
def swagger_ui():
    """Serve Swagger UI with the API documentation"""
    return flask.send_from_directory("static", "swagger.html")


@bp.route("/api/login", methods=["POST"], endpoint="login")
@csrf.exempt
def login():
    return "Obsolete API", 404


@bp.route("/api/logout", endpoint="logout")
def logout():
    return "Obsolete API", 404
