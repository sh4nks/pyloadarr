import contextlib
import errno
import logging
import os
import socket
import threading
from typing import Any

from cheroot import makefile, wsgi
from cheroot.server import HTTPConnection
from cheroot.ssl.builtin import BuiltinSSLAdapter
from werkzeug.serving import WSGIRequestHandler, run_simple

from pyload.core import Core

from .app import create_app


class KeepAliveRequestHandler(WSGIRequestHandler):
    protocol_version = "HTTP/1.1"


class StreamWriter(makefile.StreamWriter):
    def close(self) -> None:
        #: cheroot leaves this to Python, which closes the writer when it deletes it.
        #: What a browser that left did not take is still unsent then, the socket
        #: refuses it, and Python would report that on stderr.
        with contextlib.suppress(OSError):
            super().close()


class Connection(HTTPConnection):
    def __init__(self, server: Any, sock: socket.socket, makefile: Any) -> None:
        super().__init__(server, sock, makefile)
        self.wfile = StreamWriter(sock, "wb", self.wbufsize)


# TODO: make configurable to serve API
class WebServerThread(threading.Thread):
    def __init__(self, pycore: Core) -> None:
        super().__init__()
        self.daemon = True

        self.pyload = pycore
        self._ = pycore._

        self.develop = self.pyload.config.get("webui", "develop")

        self.use_ssl = self.pyload.config.get("webui", "use_ssl")
        self.certfile = self.pyload.config.get("webui", "ssl_certfile")
        self.keyfile = self.pyload.config.get("webui", "ssl_keyfile")
        self.certchain = self.pyload.config.get("webui", "ssl_certchain") or None

        self.host = self.pyload.config.get("webui", "host")
        self.port = self.pyload.config.get("webui", "port")

        self.app = create_app(self.pyload)
        self.log = self.app.logger

    def _run_develop(self) -> None:
        # TODO: inject our custom logger in werkzeug code?
        # NOTE: use_reloader=True -> 'ValueError: signal only works in main thread'
        run_simple(
            self.host,
            self.port,
            self.app,
            use_debugger=True,
            use_reloader=False,
            threaded=True,
            request_handler=KeepAliveRequestHandler,
        )

    def _run_produc(self) -> None:
        bind_addr = (self.host, self.port)
        self.server = wsgi.Server(
            bind_addr, self.app, server_name="pyLoad/{}".format(self.pyload.version),
            request_queue_size=512
        )
        self.server.ConnectionClass = Connection

        if self.use_ssl:
            if not (self.certfile and self.keyfile and os.path.exists(self.certfile) and os.path.exists(self.keyfile)):
                self.log.fatal(
                    self._(
                        "** FATAL ERROR ** Use HTTPS is enabled but no certificate and/or key file(s) are provided | Exiting pyLoad"
                    )
                )
                self.pyload.api.kill()
                return
            try:
                self.server.ssl_adapter = BuiltinSSLAdapter(
                    self.certfile, self.keyfile, self.certchain
                )
            except Exception as exc:
                self.log.fatal(
                    self._("** FATAL ERROR ** Cannot use HTTPS: {} | Exiting pyLoad").format(exc),
                    exc_info=self.pyload.debug > 0,
                    stack_info=self.pyload.debug > 2,
                )
                self.pyload.api.kill()
                return

        #: hack cheroot to use our custom logger
        self.server.error_log = lambda *args, **kwargs: self.log.log(  # type: ignore[method-assign]
            kwargs.get("level", logging.INFO), args[0], exc_info=self.pyload.debug > 0
        )

        self.server.start()

    def stop(self) -> None:
        if not self.develop:
            self.server.stop()
        else:
            pass
            # TODO: Not implemented

    def run(self) -> None:
        if self.use_ssl and self.develop:
            self.log.fatal(
                self._(
                    "** FATAL ERROR ** Development mode does not support HTTPS, please disable development mode to use HTTPS | Exiting pyLoad"
                )
            )
            self.pyload.api.kill()
            return

        self.log.info(
            self._("Starting webserver: {scheme}://{host}:{port}").format(
                scheme="https" if self.use_ssl else "http",
                host=f"[{self.host}]" if ":" in self.host else self.host,
                port=self.port,
            )
        )

        try:
            if self.develop:
                self._run_develop()
            else:
                self._run_produc()

        except OSError as exc:
            #: cheroot raises socket.error without errno, the cause is only in the message
            if f"Errno {errno.EADDRINUSE}" in str(exc) or "WinError 10048" in str(exc):
                self.log.fatal(
                    self._(
                        "** FATAL ERROR ** Could not start web server - Address Already in Use | Exiting pyLoad"
                    )
                )
                self.pyload.api.kill()
            else:
                raise
