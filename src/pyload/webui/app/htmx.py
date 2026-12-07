import json

import flask
from flask_wtf.csrf import generate_csrf

from .auth import current_user, login_required


def send_browser_to_login():
    response = flask.Response(status=401)
    response.headers["HX-Redirect"] = flask.url_for("app.login")
    return response


def fragment(perm):
    return login_required(perm, unauthorized=send_browser_to_login)


def send_fresh_csrf_token(response):
    if current_user.is_authenticated:
        response.headers["X-CSRFToken"] = generate_csrf()
    return response


def with_events(body, **events):
    response = flask.make_response(body)
    response.headers["HX-Trigger"] = json.dumps(events)
    return response


def opening_dialog(body, dialog_id):
    response = flask.make_response(body)
    response.headers["HX-Trigger-After-Settle"] = json.dumps(
        {"openDialog": {"id": dialog_id}}
    )
    return response


def not_modified_or(body):
    response = flask.make_response(body)
    response.add_etag(weak=True)
    return response.make_conditional(flask.request)
