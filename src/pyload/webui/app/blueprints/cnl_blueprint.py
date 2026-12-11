import os
from base64 import standard_b64decode
from urllib.parse import unquote

import flask
from flask.typing import ResponseReturnValue
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from werkzeug.utils import secure_filename

from pyload import g
from pyload.core.datatypes.enums import Destination
from pyload.core.utils.misc import eval_js

from ..extensions import api, csrf
from ..helpers import get_client_ip, is_loopback_request

#: url_prefix here is intentional since it should not be affected by path prefix
bp = flask.Blueprint("flash", __name__, url_prefix="/")
csrf.exempt(bp)


@bp.before_request
def refuse_while_disabled() -> ResponseReturnValue | None:
    if not api.get_config_value("ClickNLoad", "enabled", "plugin"):
        return "Click'N'Load is disabled", 404
    return None


@bp.before_request
def local_check() -> ResponseReturnValue | None:
    """Restrict Click'N'Load endpoints to requests from the local machine."""
    http_host = flask.request.environ.get("HTTP_HOST")
    if http_host not in ("localhost:9666", "127.0.0.1:9666", "[::1]:9666"):
        flask.current_app.logger.error("local_check: Refusing Connection")
        return "Forbidden", 403

    remote_addr = get_client_ip(ignore_proxyfix=True)
    if g.get("web_addr") != remote_addr and not is_loopback_request(check_source=False):
        flask.current_app.logger.error(f"local_check: Refusing Connection from {remote_addr}")
        return "Forbidden", 403

    if flask.request.method == "OPTIONS":
        return "", 200
    return None


@bp.after_request
def add_cors(response: flask.Response) -> flask.Response:
    response.headers.update({
        'Access-Control-Max-Age': 1800,
        'Access-Control-Allow-Origin': "http://127.0.0.1:9666",
        'Access-Control-Allow-Methods': "OPTIONS, GET, POST"
    })
    return response

@bp.route("/flash/", methods=["GET", "POST", "OPTIONS"], endpoint="index")
@bp.route("/flash/<id>", methods=["GET", "POST", "OPTIONS"], endpoint="index")
def index(id: str = "0") -> ResponseReturnValue:
    return "JDownloader\r\n"


@bp.route("/flash/add", methods=["POST", "OPTIONS"], endpoint="add")
def add() -> ResponseReturnValue:
    package = flask.request.form.get(
        "package", flask.request.form.get("source", flask.request.form.get("referer"))
    )

    urls = flask.request.form["urls"].split()
    if not urls:
        return "failed no urls\r\n", 500

    pack_password = flask.request.form.get("passwords")

    try:
        if package:
            package_ids = [api.add_package(package, urls, Destination.COLLECTOR)]
        else:
            package_ids = api.generate_and_add_packages(urls, Destination.COLLECTOR)
    except Exception as exc:
        return "failed " + str(exc) + "\r\n", 500

    if pack_password:
        for package_id in package_ids:
            api.set_package_data(package_id, {"password": pack_password})

    return "success\r\n"


@bp.route("/flash/addcrypted", methods=["POST", "OPTIONS"], endpoint="addcrypted")
def addcrypted() -> ResponseReturnValue:
    package = flask.request.form.get(
        "package", flask.request.form.get("source", flask.request.form.get("referer"))
    )
    if not package:
        return "failed: no package name\r\n", 400
    dl_path = api.get_config_value("general", "storage_folder")
    safe_name = secure_filename(package)
    dlc_path = os.path.abspath(os.path.join(dl_path, safe_name + ".dlc"))
    # Ensure dlc_path is within dl_path
    if not safe_name or not dlc_path.startswith(os.path.abspath(dl_path) + os.sep):
        return "failed: invalid package name\r\n", 400
    dlc = flask.request.form["crypted"].replace(" ", "+")
    os.makedirs(dl_path, exist_ok=True)
    with open(dlc_path, mode="w") as fp:
        fp.write(dlc)

    pack_password = flask.request.form.get("passwords")

    try:
        pack = api.add_package(package, [dlc_path], Destination.COLLECTOR)
    except Exception as exc:
        return "failed " + str(exc) + "\r\n", 500
    else:
        if pack_password:
            api.set_package_data(pack, {"password": pack_password})

        return "success\r\n"


@bp.route("/flash/addcrypted2", methods=["POST", "OPTIONS"], endpoint="addcrypted2")
def addcrypted2() -> ResponseReturnValue:
    def decrypt(crypted: bytes, key: bytes, IV: bytes) -> str:
        algorithm = algorithms.AES(key)
        cipher = Cipher(algorithm, modes.CBC(IV), backend=default_backend())
        decryptor = cipher.decryptor()
        decrypted = decryptor.update(crypted) + decryptor.finalize()

        try:
            unpadder = padding.PKCS7(algorithm.block_size).unpadder()
            decrypted = unpadder.update(decrypted) + unpadder.finalize()
        except ValueError:
            pass

        decrypted = decrypted.replace(b"\x00", b"")
        return decrypted.decode().strip()

    package = flask.request.form.get(
        "package", flask.request.form.get("source", flask.request.form.get("referer"))
    )
    jk = flask.request.form["jk"]
    pack_password = flask.request.form.get("passwords")

    crypted = standard_b64decode(unquote(flask.request.form["crypted"].replace(" ", "+")))
    if len(crypted) % 16 != 0:
        return "Encrypted data length must be multiple of 16 bytes", 500

    try:
        jk = eval_js(f"{jk} f()")
        key = bytes.fromhex(str(jk).strip())
    except Exception as exc:
        flask.current_app.logger.error(f"ClickNLoad key decryption failed: {exc}")
        return "Could not decrypt key", 500

    if len(key) != 16:
        return "Key must be 16 bytes", 500

    try:
        decrypted_urls = decrypt(crypted, key, key)
    except UnicodeDecodeError:
        try:
            decrypted_urls = decrypt(crypted[16:], key, crypted[:16])
        except UnicodeDecodeError:
            return "Decrypted output is invalid UTF-8", 500

    urls = [url.strip() for url in decrypted_urls.splitlines() if url.strip()]
    if not urls:
        return "failed no urls\r\n", 500

    try:
        if package:
            package_ids = [api.add_package(package, urls, Destination.COLLECTOR)]
        else:
            package_ids = api.generate_and_add_packages(urls, Destination.COLLECTOR)
    except Exception as exc:
        return "failed " + str(exc) + "\r\n", 500
    else:
        if pack_password:
            for package_id in package_ids:
                api.set_package_data(package_id, {"password": pack_password})

        return "success\r\n"


@bp.route("/flashgot", methods=["POST", "OPTIONS"], endpoint="flashgot")
@bp.route("/flashgot_pyload", methods=["POST", "OPTIONS"], endpoint="flashgot")
def flashgot() -> ResponseReturnValue:
    if flask.request.referrer not in (
        "http://localhost:9666/flashgot",
        "http://127.0.0.1:9666/flashgot",
    ):
        flask.abort(403)

    package = flask.request.form.get("package")
    urls = [url.strip() for url in flask.request.form["urls"].splitlines() if url.strip()]
    # folder = flask.request.form.get('dir', None)
    autostart = flask.request.form.get("autostart", 0, type=int)

    if package:
        api.add_package(package, urls, Destination.QUEUE if autostart else Destination.COLLECTOR)
    else:
        api.generate_and_add_packages(urls, Destination.QUEUE if autostart else Destination.COLLECTOR)

    return ""


@bp.route("/crossdomain.xml", methods=["GET", "OPTIONS"], endpoint="crossdomain")
def crossdomain() -> ResponseReturnValue:
    rep = '<?xml version="1.0"?>\n'
    rep += '<!DOCTYPE cross-domain-policy SYSTEM "http://www.macromedia.com/xml/dtds/cross-domain-policy.dtd">\n'
    rep += "<cross-domain-policy>\n"
    rep += '<allow-access-from domain="*" />\n'
    rep += "</cross-domain-policy>"
    return rep


@bp.route("/flash/checkSupportForUrl", methods=["POST", "OPTIONS"], endpoint="checksupport")
def checksupport() -> ResponseReturnValue:
    url = flask.request.form["url"]
    supported = "DefaultPlugin" not in api.check_urls([url])
    return str(supported).lower()


@bp.route("/jdcheck.js", methods=["GET", "OPTIONS"], endpoint="jdcheck")
def jdcheck() -> ResponseReturnValue:
    rep = "jdownloader=true;\r\n"
    rep += "var version='42707';\r\n"
    return flask.Response(rep, mimetype="text/javascript")
