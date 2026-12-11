import inspect
from ast import literal_eval
from collections.abc import Callable
from functools import wraps
from itertools import chain
from logging import getLogger
from typing import Any

import flask
from flask.json import jsonify
from flask.typing import ResponseReturnValue
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from pyload import APPID

from ..api_docs.openapi_specification_generator import OpenAPISpecificationGenerator
from ..auth import (
    TooManyFailedLogins,
    User,
    api_login_required,
    current_user,
    login_required,
    rate_limit,
    throttled_check_auth,
)
from ..extensions import api

bp = flask.Blueprint("api", __name__)
log = getLogger(APPID)


# accepting positional arguments, as well as kwargs via post and get
@bp.route("/api/<func>", methods=["GET", "POST"], endpoint="rpc")
@bp.route("/api/<func>/<args>", methods=["GET", "POST"], endpoint="rpc")
@rate_limit(count=100, period=60)  #: 100/minute
@api_login_required
def rpc(func: str, args: str = "") -> ResponseReturnValue:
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
        return jsonify({'error': "Access denied"}), 403

    # get path parameters
    positional_args = args.split(",") if args else []

    try:
        # get query parameters
        kwargs = dict(chain(flask.request.args.items(), flask.request.form.items()))

        call_args: list[Any] = []
        if flask.request.mimetype == "application/json":
            # get JSON request body
            call_kwargs = flask.request.get_json()
            if not isinstance(call_kwargs, dict):
                raise BadRequest("The JSON body has to be an object")
        elif flask.request.mimetype == "multipart/form-data":
            # get uploaded file - currently only single file upload possible
            if not flask.request.files:
                raise BadRequest("No file uploaded")
            name, file = next(iter(flask.request.files.items()))
            call_kwargs = {
                **{x: _parse_parameter(y) for x, y in kwargs.items()},
                name: file.read(),
            }
        else:
            call_args = [_parse_parameter(x) for x in positional_args]
            call_kwargs = {x: _parse_parameter(y) for x, y in kwargs.items()}

        method = getattr(api, func)
        try:
            inspect.signature(method).bind(*call_args, **call_kwargs)
        except TypeError as exc:
            raise BadRequest(str(exc)) from None

        response = jsonify(method(*call_args, **call_kwargs))
    except RequestEntityTooLarge:
        return jsonify({"error": "Request body too large"}), 413
    except BadRequest as exc:
        return jsonify({"error": exc.description}), 400
    except Exception:
        flask.current_app.logger.error(f"API error in '{func}'",
            exc_info=api.pyload.debug > 1,
            stack_info=api.pyload.debug > 2
        )

        return jsonify({"error": "Internal server error"}), 500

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
            return param


def too_many_failed_logins(exc: TooManyFailedLogins) -> ResponseReturnValue:
    return "Too many failed logins", 429, {"Retry-After": str(exc.retry_after)}


def ask_for_basic_auth() -> ResponseReturnValue:
    return "Authentication required", 401, {'WWW-Authenticate': 'Basic realm="Login Required"'}


def admin_required[**P](
    func: Callable[P, ResponseReturnValue],
) -> Callable[P, ResponseReturnValue]:
    """
    Lets an admin in, signed in to the web interface or sending HTTP basic auth.
    """
    view = login_required("ADMIN", unauthorized=ask_for_basic_auth)(func)

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> ResponseReturnValue:
        basic_auth = flask.request.authorization

        if basic_auth:
            try:
                user_info = throttled_check_auth(
                    basic_auth.username or "", basic_auth.password or ""
                )
            except TooManyFailedLogins as exc:
                return too_many_failed_logins(exc)
            if not user_info:
                return "Forbidden", 403
            flask.g.current_user = User.from_login(user_info)

        return view(*args, **kwargs)

    return wrapper


@bp.route("/api/openapi.json", methods=["GET"])
@admin_required
def api_docs() -> ResponseReturnValue:
    """Return OpenAPI specification JSON"""
    return OpenAPISpecificationGenerator(api=api).generate_openapi_json()


@bp.route("/api", methods=["GET"], strict_slashes=False)
@admin_required
def swagger_ui() -> ResponseReturnValue:
    """Serve Swagger UI with the API documentation"""
    return flask.send_from_directory("static", "swagger.html")
