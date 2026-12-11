from typing import Any, cast

import flask
from flask_babelplus import Babel
from flask_compress import Compress
from flask_session import Session
from flask_themes2 import Themes
from flask_wtf.csrf import CSRFProtect
from werkzeug.local import LocalProxy

from pyload.core.api import Api

api: Api = cast(Any, LocalProxy(lambda: flask.current_app.extensions["pyload_api"]))


babel = Babel()
compress = Compress()
csrf = CSRFProtect()
session = Session()
themes = Themes()
