import json
from contextlib import closing
from io import BytesIO

import pymupdf as pdf
import pytest

from scanbook_ocr.activity import listen
from scanbook_ocr.library import Library


def document(title):
    with pdf.open() as doc:
        doc.new_page().insert_text((40, 50), title)
        return doc.tobytes()


@pytest.fixture
def library(tmp_path):
    options = {"source": None, "language": "eng", "dpi": 200, "tessdata": None, "ocr": "never"}
    with closing(Library(tmp_path, options, None)) as books:
        yield books


def test_import_review_switch_and_download(library):
    assert not library.catalog()
    first = document("One")
    key = library.add("Night.pdf", BytesIO(first), len(first))
    assert json.loads(library.books[key].with_suffix(".json").read_text())["title"] == "Night"
    second = document("Two")
    other = library.add("Day.pdf", BytesIO(second), len(second))
    assert len(library.catalog()) == 2
    assert library.cover(key).startswith(b"\xff\xd8")
    assert not library.exports(key, library.settings(key))
    events = []
    with listen(lambda stage, done, total: events.append((stage, done, total))):
        token = library.open(key)
    assert ("Preparing pages", 1, 1) in events
    exports = library.exports(key, library.settings(key))
    assert set(exports) == {"epub", "markdown", "pdf", "report"}
    assert "One" in exports["markdown"].read_text()
    previous = library.studio
    assert library.open(other) != token
    assert previous.doc.is_closed
    assert library.active == other
    assert "Two" in library.exports(other, library.current)["markdown"].read_text()
    assert len(library.catalog()) == 2
    assert library.books[key].read_bytes() == first


def test_reject_duplicate_and_invalid_uploads(library):
    data = document("Hello")
    key = library.add("Book.pdf", BytesIO(data), len(data))
    with pytest.raises(ValueError, match="already exists"):
        library.add("Book.pdf", BytesIO(data), len(data))
    with pytest.raises((ValueError, RuntimeError)):
        library.add("Bad.pdf", BytesIO(b"bad"), 3)
    assert library.books[key].read_bytes() == data
    assert len(library.catalog()) == 1


def test_invalid_config_does_not_break_other_books(library):
    data = document("Hello")
    key = library.add("Good.pdf", BytesIO(data), len(data))
    other = library.add("Broken.pdf", BytesIO(data), len(data))
    library.books[other].with_suffix(".json").write_text("{")
    catalog = {book["id"]: book for book in library.catalog()}
    assert "error" in catalog[other] and "error" not in catalog[key]
    token = library.open(key)
    with pytest.raises(json.JSONDecodeError):
        library.open(other)
    assert library.token == token


def test_settings_draft_validation_and_stale_edits(library):
    path = library.root / "A_book.pdf"
    path.write_bytes(document("Sample"))
    (entry,) = library.catalog()
    key = entry["id"]
    assert not entry["configured"]
    original = library.configuration(key)
    assert original["revision"] is None
    config = json.loads(original["text"])
    assert config["title"] == "A book" and config["locale"] == "en"
    config["corrections"] = {"all": {"typo": "word"}}
    saved = library.update_config(key, {"config": config, "revision": None})
    with pytest.raises(ValueError, match="changed elsewhere"):
        library.update_config(key, {"config": config, "revision": None})
    with pytest.raises(ValueError, match="Page numbers"):
        library.update_config(
            key, {"config": {**config, "start": 2}, "revision": saved["revision"]}
        )
    assert library.configuration(key) == saved
    assert library.settings(key)["config"] == config
