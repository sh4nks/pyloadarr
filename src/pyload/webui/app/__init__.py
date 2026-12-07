#       ____________
#   ___/       |    \_____________ _                 _ ___
#  /        ___/    |    _ __ _  _| |   ___  __ _ __| |   \
# /    \___/  ______/   | '_ \ || | |__/ _ \/ _` / _` |    \
# \            ◯ |      | .__/\_, |____\___/\__,_\__,_|    /
#  \_______\    /_______|_|   |__/________________________/
#           \  /
#            \/

import os
from functools import cache

import flask
import jinja2
from flask_wtf.csrf import CSRFError
from werkzeug.local import LocalProxy
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.middleware.proxy_fix import ProxyFix

from pyload import APPID
from pyload.core.api import Perms
from pyload.core.utils import format

from .auth import FailedLoginThrottle, current_user
from .blueprints import api_bp, app_bp, cnl_bp, fragments_bp, settings_fragments_bp
from .config import flask_config
from .extensions import api, babel, compress, csrf, session, themes
from .helpers import JSONProvider, has_service, render_template


def create_app(core, config_overrides=None):
    app = flask.Flask(__name__)

    configure_app(app, core, config_overrides)
    configure_extensions(app, core)
    configure_blueprints(app)
    configure_template_filters(app)
    configure_context_processors(app)
    configure_before_handlers(app)
    configure_after_handlers(app)
    configure_errorhandlers(app)

    return app


def configure_app(app, core, config_overrides):
    app.logger = core.log.getChild("webui")
    app.json = JSONProvider(app)

    app.config.from_mapping(flask_config(core))
    app.config.from_prefixed_env("PYLOADARR")
    app.config.update(config_overrides or {})

    configure_proxy_fix(app, app.config["TRUSTED_PROXY_COUNT"])
    configure_path_prefix(app)

    jinja_cache = os.path.join(core.api.get_cachedir(), "jinja")
    os.makedirs(jinja_cache, exist_ok=True)

    # NOTE: enable auto escape for all file extensions (including .js)
    #       maybe this will break .txt rendering, but we don't render this kind of files actually
    #       that does not change 'default_for_string=False' (by default)
    app.jinja_env.autoescape = jinja2.select_autoescape(default=True)
    app.jinja_env.bytecode_cache = jinja2.FileSystemBytecodeCache(jinja_cache)


def configure_proxy_fix(app, trusted_proxy_count):
    if trusted_proxy_count < 0:
        raise ValueError("Trusted proxy count must not be negative")

    if trusted_proxy_count:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=trusted_proxy_count)


def configure_path_prefix(app):
    """
    Serve the app under its path prefix, while Click'N'Load, which browsers
    only look for at the root, stays there.
    """
    path_prefix = app.config["APPLICATION_ROOT"].rstrip("/")
    if path_prefix:
        app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {path_prefix: app.wsgi_app})


def configure_extensions(app, core):
    app.extensions["pyload_api"] = core.api
    app.extensions["login_throttle"] = FailedLoginThrottle()

    babel.init_app(app)
    compress.init_app(app)
    csrf.init_app(app)
    session.init_app(app)
    themes.init_app(app, app_identifier=APPID, theme_url_prefix="/web/_themes")


def configure_blueprints(app):
    app.register_blueprint(app_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(cnl_bp)
    app.register_blueprint(fragments_bp)
    app.register_blueprint(settings_fragments_bp)


def configure_template_filters(app):
    app.jinja_env.filters["formatsize"] = format.size
    app.jinja_env.globals["has_service"] = has_service


def configure_context_processors(app):
    @app.context_processor
    def inject_user():
        return {
            "user": current_user,
            "perms": {
                name: current_user.can(name) for name in [*Perms.__members__, "ADMIN"]
            },
        }

    @app.context_processor
    def inject_server_status():
        if not current_user.is_authenticated:
            return {"status": {}}

        read_when_rendered = LocalProxy(cache(api.status_server))
        return {"status": read_when_rendered}


def configure_before_handlers(app):
    @app.before_request
    def enforce_path_prefix():
        path_prefix = app.config["APPLICATION_ROOT"].rstrip("/")
        is_under_prefix = flask.request.script_root == path_prefix
        if not is_under_prefix and flask.request.blueprint != cnl_bp.name:
            flask.abort(404)


def configure_after_handlers(app):
    @app.after_request
    def set_security_headers(response):
        if not api.get_config_value("webui", "allow_iframe"):
            response.headers["Content-Security-Policy"] = "frame-ancestors 'self';"
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        if flask.request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


def configure_errorhandlers(app):
    @app.errorhandler(CSRFError)
    def csrf_token_invalid(error):
        app.logger.debug(f"CSRF Error: {error.description}")
        if flask.request.is_json:
            return flask.jsonify({"error": "CSRF token is invalid"}), 400
        return "CSRF token is invalid", 400

    @app.errorhandler(404)
    def page_not_found(error):
        app.logger.debug(f"Error 404 - Requested URL: {flask.request.base_url}")
        messages = [f"Error {error.code}: {error.description}"]
        return render_template("error.html", messages=messages), 404

    @app.errorhandler(500)
    def server_error_page(error):
        messages = ["Error: exception occurred while processing the request"]
        return render_template("error.html", messages=messages), 500
