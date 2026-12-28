import subprocess
import sys
from pathlib import Path

import pytest

from scanbook_ocr import web
from scanbook_ocr.cli import main


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    book = tmp_path / "books/night"
    book.mkdir(parents=True)
    (book / "night.pdf").touch()
    (book / "night_searchable.pdf").touch()
    (book / "night.json").write_text('{"title":"Night"}')
    (book / "output/.scanbook").mkdir(parents=True)
    (book / "corrected").mkdir()
    (book / "corrected/night.edits.json").write_text("{}")
    options = {}
    monkeypatch.setattr(web, "serve", lambda args, dictionary, **kw: options.update(args, **kw))
    return book, options


@pytest.mark.parametrize(
    "args",
    [["night"], ["review", "1"], ["review", "night"], ["books/night/night.pdf", "--proofread"]],
)
def test_resume(library, monkeypatch, args):
    book, options = library
    monkeypatch.setattr(sys, "argv", ["scanbook", *args])
    main()
    assert options["source"].resolve() == book / "night.pdf"
    assert options["config"] == {"title": "Night"}
    assert options["output"] == book / "corrected"
    assert options["cache"] == book / "output/.scanbook"
    assert options["review"] and not options["force"]


def test_direct_script_list(library):
    script = Path(__file__).resolve().parents[1] / "src/scanbook_ocr/cli.py"
    result = subprocess.run(
        [sys.executable, str(script), "list"], check=True, capture_output=True, text=True
    )
    assert "night.pdf" in result.stdout and "_searchable" not in result.stdout


def test_choose_book(library, monkeypatch, capsys):
    book, options = library
    (book.parent / "sun.PDF").touch()
    monkeypatch.setattr(sys, "argv", ["scanbook", "--list"])
    main()
    listing = capsys.readouterr().out
    assert "sun.PDF" in listing and "night.pdf" in listing and "_searchable" not in listing
    assert not options
    monkeypatch.setattr(sys, "argv", ["scanbook"])
    main()
    assert options["source"] is None
    assert options["root"].resolve() == book.parent
    monkeypatch.setattr(sys, "argv", ["scanbook", "review", "2", "--no-browser"])
    main()
    assert not options["browser"]
    assert options["source"].name == "sun.PDF"
    assert options["output"] == book.parent / "proof"


def test_folder_library(library, monkeypatch):
    book, options = library
    monkeypatch.setattr(sys, "argv", ["scanbook", "library", str(book)])
    main()
    assert options["source"] is None
    assert options["root"] == book


def test_explicit_paths(library, monkeypatch):
    book, options = library
    monkeypatch.chdir(book)
    monkeypatch.setattr(sys, "argv", ["scanbook", "-o", "draft", "--cache", "cache"])
    main()
    assert str(options["output"]) == "draft"
    assert str(options["cache"]) == "cache"
