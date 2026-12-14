"""What the web server thread does when it cannot serve as configured."""

import errno
import logging
import socket

import pytest
from cheroot import makefile, wsgi

from pyload.webui import webserver_thread


@pytest.fixture
def webserver(pyload_core, monkeypatch):
    monkeypatch.setattr(pyload_core.webserver, "develop", False)
    return pyload_core.webserver


@pytest.fixture
def exits(pyload_core, monkeypatch):
    calls = []
    monkeypatch.setattr(pyload_core.api, "kill", lambda: calls.append("exit"))
    return calls


@pytest.fixture
def starts(monkeypatch):
    calls = []
    monkeypatch.setattr(wsgi.Server, "start", lambda server: calls.append("start"))
    monkeypatch.setattr(
        webserver_thread, "run_simple", lambda *args, **kwargs: calls.append("start")
    )
    return calls


def test_web_server_starts_without_https(webserver, exits, starts):
    webserver.run()

    assert starts == ["start"]
    assert exits == []


def test_writer_with_unsent_data_for_a_closed_connection_closes_quietly(webserver, starts):
    webserver.run()
    ours, theirs = socket.socketpair()
    connection = webserver.server.ConnectionClass(webserver.server, ours, makefile.MakeFile)
    theirs.close()

    with pytest.raises(OSError):
        connection.wfile.write(b"for a browser that left")
    connection.wfile.close()

    assert connection.wfile.closed


def test_pyload_exits_when_https_has_no_certificate(
    webserver, exits, starts, monkeypatch, tmp_path
):
    monkeypatch.setattr(webserver, "use_ssl", True)
    monkeypatch.setattr(webserver, "certfile", str(tmp_path / "missing.crt"))
    monkeypatch.setattr(webserver, "keyfile", str(tmp_path / "missing.key"))

    webserver.run()

    assert exits == ["exit"]
    assert starts == []


def test_pyload_exits_when_the_certificate_cannot_be_read(
    webserver, exits, starts, monkeypatch, tmp_path
):
    certfile = tmp_path / "broken.crt"
    certfile.write_text("not a certificate")
    monkeypatch.setattr(webserver, "use_ssl", True)
    monkeypatch.setattr(webserver, "certfile", str(certfile))
    monkeypatch.setattr(webserver, "keyfile", str(certfile))

    webserver.run()

    assert exits == ["exit"]
    assert starts == []


def test_pyload_exits_when_https_is_on_in_development_mode(
    webserver, exits, starts, monkeypatch
):
    monkeypatch.setattr(webserver, "use_ssl", True)
    monkeypatch.setattr(webserver, "develop", True)

    webserver.run()

    assert exits == ["exit"]
    assert starts == []


@pytest.mark.parametrize(
    "address_in_use, cause",
    [
        (98, "[Errno 98] Address already in use"),
        (10048, "[WinError 10048] Only one usage of each socket address is permitted"),
    ],
    ids=["linux", "windows"],
)
def test_pyload_exits_when_the_port_is_taken(
    webserver, exits, monkeypatch, address_in_use, cause
):
    def start(server):
        raise OSError(f"No socket could be created -- (('0.0.0.0', 8000): {cause})")

    monkeypatch.setattr(errno, "EADDRINUSE", address_in_use)
    monkeypatch.setattr(wsgi.Server, "start", start)

    webserver.run()

    assert exits == ["exit"]


def test_other_start_errors_are_raised(webserver, exits, monkeypatch):
    def start(server):
        raise OSError()

    monkeypatch.setattr(wsgi.Server, "start", start)

    with pytest.raises(OSError):
        webserver.run()

    assert exits == []


@pytest.mark.parametrize(
    "arguments, level",
    [({}, logging.INFO), ({"level": logging.WARNING}, logging.WARNING)],
    ids=["default", "given"],
)
def test_cheroot_messages_are_logged_at_their_own_level(
    webserver, starts, caplog, arguments, level
):
    webserver.run()

    with caplog.at_level(logging.DEBUG):
        webserver.server.error_log("message from cheroot", **arguments)

    assert [
        record.levelno
        for record in caplog.records
        if record.getMessage() == "message from cheroot"
    ] == [level]
