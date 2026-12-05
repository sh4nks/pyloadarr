from functools import wraps

import flask

from ..helpers import (
    clear_session,
    is_authenticated,
    parse_permissions,
    render_template,
)

bp = flask.Blueprint("fragments", __name__)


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

            if not parse_permissions(session).get(perm):
                return "Forbidden", 403

            return func(*args, **kwargs)

        return wrapper

    return decorator


@bp.route("/fragments/status", endpoint="status")
@fragment("LIST")
def status():
    return render_template("fragments/status.html")


@bp.route("/fragments/downloads", endpoint="downloads")
@fragment("LIST")
def downloads():
    api = flask.current_app.config["PYLOAD_API"]
    return render_template("fragments/downloads.html", downloads=api.status_downloads())
