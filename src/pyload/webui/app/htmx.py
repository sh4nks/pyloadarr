import json
from collections.abc import Callable
from typing import Any

import flask
from flask.typing import ResponseReturnValue
from flask_wtf.csrf import generate_csrf
from werkzeug.wrappers import Response as BaseResponse

from .auth import current_user, login_required


def send_browser_to_login() -> flask.Response:
    response = flask.Response(status=401)
    response.headers["HX-Redirect"] = flask.url_for("app.login")
    return response


def fragment[**P](
    perm: str,
) -> Callable[[Callable[P, ResponseReturnValue]], Callable[P, ResponseReturnValue]]:
    return login_required(perm, unauthorized=send_browser_to_login)


def send_fresh_csrf_token(response: flask.Response) -> flask.Response:
    if current_user.is_authenticated:
        response.headers["X-CSRFToken"] = generate_csrf()
    return response


def with_events(body: str, **events: Any) -> flask.Response:
    response = flask.make_response(body)
    response.headers["HX-Trigger"] = json.dumps(events)
    return response


def opening_dialog(body: str, dialog_id: str) -> flask.Response:
    response = flask.make_response(body)
    response.headers["HX-Trigger-After-Settle"] = json.dumps(
        {"openDialog": {"id": dialog_id}}
    )
    return response


def not_modified_or(body: str) -> BaseResponse:
    response = flask.make_response(body)
    response.add_etag(weak=True)
    return response.make_conditional(flask.request)
