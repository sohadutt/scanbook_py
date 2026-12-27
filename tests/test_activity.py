import sys

import pytest

from scanbook_ocr.activity import log, session, track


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
