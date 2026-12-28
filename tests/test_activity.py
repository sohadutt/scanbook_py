import sys
from http.client import HTTPConnection
from http.server import HTTPServer
from types import SimpleNamespace

import pytest

from scanbook_ocr.activity import log, server_activity, session, track
from scanbook_ocr.web import handler


def test_server_terminal_and_log_redact_requests(tmp_path, capsys):
    path = tmp_path / "server.log"
    library = SimpleNamespace(catalog=list, studio=None, token=None)
    previous = list(log.handlers)
    with (
        session(path),
        server_activity(),
        HTTPServer(("127.0.0.1", 0), handler(library, "/private-token/", None)) as server,
    ):
        for method, route, status in [
            ("GET", "books?secret-query", 200),
            ("GET", "review/secret-id/scan/23", 409),
            ("POST", "config/secret-book", 403),
        ]:
            client = HTTPConnection(*server.server_address, timeout=2)
            client.request(
                method, "/private-token/" + route, "private-body" if method == "POST" else None
            )
            server.handle_request()
            assert client.getresponse().status == status
            client.close()
        log.info("Imported test\x1b[31m.pdf")
    terminal = capsys.readouterr().err
    assert "\x1b" not in terminal
    assert log.handlers == previous
    for text in (terminal, path.read_text()):
        assert "GET books → 200" in text and " ms)" in text
        assert "GET review/scan → 409" in text
        assert "POST config → 403" in text
        assert "private-" not in text and "secret-" not in text


def test_progress_and_session_log(tmp_path, capsys, monkeypatch):
    path = tmp_path / "logs/run.log"
    previous = list(log.handlers)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    with session(path):
        assert list(track(range(4), "Processing", 4)) == list(range(4))
    captured = capsys.readouterr()
    assert not captured.out
    assert "100%" in captured.err and "4/4" in captured.err
    assert "Processing: 4/4" in path.read_text()
    assert log.handlers == previous


def test_redirected_and_silent_progress(tmp_path, capsys):
    path = tmp_path / "run.log"
    with session(path):
        list(track(range(100), "Scanning", 100))
    output = capsys.readouterr().err
    assert output.count("Scanning:") == 4 and "\r" not in output
    with session(path, progress=False):
        list(track(range(3), "Reading", 3))
    assert "Reading" not in capsys.readouterr().err
    assert "Reading: 3/3" in path.read_text()


def test_failure_location_without_private_content(tmp_path):
    path = tmp_path / "run.log"
    with pytest.raises(ValueError), session(path):
        raise ValueError("private passage")
    text = path.read_text()
    assert "ValueError" in text and "test_activity.py" in text
    assert "private passage" not in text
