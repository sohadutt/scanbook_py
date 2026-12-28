import json
from concurrent.futures import Future
from contextlib import closing
from urllib.error import HTTPError

import pytest

from scanbook_ocr import updates

SHA = "a" * 40


@pytest.mark.parametrize("release", ["v0.10.0", "0.10", "v0.10", None])
def test_version_check_pins_project_metadata(monkeypatch, release):
    def remote(url, accept=None):
        if url.endswith("/releases/latest"):
            if release:
                return json.dumps({"tag_name": release})
            raise HTTPError(url, 404, "No release", {}, None)
        if url.endswith("/commits/" + (release or "main")):
            return SHA
        assert url.endswith(f"/{SHA}/pyproject.toml")
        return '[project]\nname="scanbook-ocr"\nversion="0.10.0"'

    monkeypatch.setattr(updates, "read_remote", remote)
    monkeypatch.setattr(updates, "__version__", "0.9.0")
    assert updates.latest()["available"]
    monkeypatch.setattr(updates, "__version__", "0.10.0")
    assert not updates.latest()["available"]


def test_mismatched_release_explains_versions_and_blocks_install(monkeypatch):
    responses = iter([
        '{"tag_name":"0.2"}',
        SHA,
        '[project]\nname="scanbook-ocr"\nversion="0.1.0"',
    ])
    monkeypatch.setattr(updates, "read_remote", lambda *args: next(responses))
    monkeypatch.setattr(updates, "__version__", "0.0.9")
    with closing(updates.Updates()) as service:
        service.check = Future()
        service.check.set_result(updates.latest())
        info = service.status()
        assert "release 0.2 declares package version 0.1.0" in info["error"]
        assert not info["available"] and "revision" not in info
        with pytest.raises(ValueError, match="Update unavailable"):
            service.apply(SHA)


def test_offline_check_keeps_current_version():
    with closing(updates.Updates()) as service:
        service.check = Future()
        assert service.status()["checking"]
        service.check.set_exception(OSError("offline"))
        info = service.status()
        assert info["current"] == updates.__version__ and info["error"]
        with pytest.raises(ValueError):
            service.apply(SHA)


def test_update_requires_checked_revision_and_restart(monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "install", lambda sha: calls.append(sha) or "scanbook")
    with closing(updates.Updates()) as service:
        service.check = Future()
        service.check.set_result({"available": True, "revision": SHA, "latest": "1.0.0"})
        with pytest.raises(ValueError):
            service.apply("b" * 40)
        assert service.apply(SHA)["restart"] == "scanbook"
        with pytest.raises(ValueError):
            service.apply(SHA)
        assert calls == [SHA]


def test_dirty_checkout_blocks_update(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / "src/scanbook_ocr").mkdir(parents=True)
    monkeypatch.setattr(updates, "ROOT", tmp_path)
    commands = {"branch": "main", "status": " M README.md"}
    monkeypatch.setattr(updates, "run", lambda *args, **kw: commands[args[1]])
    with pytest.raises(ValueError, match="Local changes"):
        updates.install(SHA)
