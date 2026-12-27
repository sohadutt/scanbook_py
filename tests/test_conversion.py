import os
import sys
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pymupdf as pdf
import pytest

from scanbook_ocr import convert
from scanbook_ocr.cli import main


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "My book.pdf"
    with pdf.open() as doc:
        for index in range(2):
            page = doc.new_page(width=360, height=240)
            page.insert_text((30, 80), f"Hello reader {index} & friends", fontsize=20)
        doc.set_toc([[1, "Opening", 1], [1, "Finale", 2]])
        doc.save(path)
    return path


def test_native_book(source):
    before = source.read_bytes()
    md, searchable, epub = convert(source, language="eng")
    assert "Hello reader 1 & friends" in md.read_text()
    assert "[Finale](#page-2)" in md.read_text()
    with pdf.open(searchable) as doc:
        assert len(doc) == 2 and doc.get_toc()[1][1] == "Finale"
    with ZipFile(epub) as archive:
        assert archive.read("mimetype") == b"application/epub+zip"
        for name in archive.namelist():
            if name.endswith((".xml", ".xhtml", ".opf", ".ncx")):
                ElementTree.fromstring(archive.read(name))
        assert b"&amp; friends" in archive.read("EPUB/part1.xhtml")
    with pytest.raises(FileExistsError):
        convert(source)
    assert source.read_bytes() == before


def test_illustrations_and_cover(source):
    md, _, book = convert(source, config={"cover": [0, 0, 1, 1], "illustrations": [2]})
    assert "My%20book_searchable.pdf#page=2" in md.read_text()
    with ZipFile(book) as archive:
        assert archive.read("EPUB/bengali.ttf")
        assert archive.read("EPUB/cover.jpg")
        assert archive.read("EPUB/illustration2.jpg")


@pytest.mark.parametrize(
    "options",
    [
        {"workers": 0},
        {"config": {"start": 3}},
        {"config": {"cover": [1, 1, 0, 0]}},
        {"config": {"chapters": [{"page": 1, "title": ""}]}},
        {"config": {"chapters": [{"page": 1}]}},
        {"config": {"chapters": [{"page": 1, "title": "A", "centered": "false"}]}},
        {"config": {"cover": True}},
        {"config": {"contents": "2"}},
        {"config": {"title": 42}},
        {"config": {"corrections": []}},
        {"config": {"corrections": {"3": {}}}},
        {"config": {"corrections": {"1": []}}},
        {"config": {"corrections": {"all": {"two words": "one"}}}},
        {"config": {"corrections": {"all": {"bad": None}}}},
    ],
)
def test_invalid_settings(source, options):
    with pytest.raises(ValueError):
        convert(source, **options)
    assert not source.with_suffix(".epub").exists()


def test_documented_cli(tmp_path, monkeypatch):
    folder = tmp_path / "books" / "night"
    folder.mkdir(parents=True)
    with pdf.open() as doc:
        for n in range(1, 8):
            doc.new_page().insert_text((50, 50), f"Body page {n}")
        doc.save(folder / "night.pdf")
    settings = Path(__file__).resolve().parents[1] / "examples/book.json"
    monkeypatch.chdir(folder)
    monkeypatch.setattr(
        sys,
        "argv",
        ["scanbook", "night.pdf", "--config", str(settings), "-l", "eng", "-o", "output"],
    )
    main()
    output = folder / "output"
    with ZipFile(output / "night.epub") as archive:
        assert b"The Lantern" in archive.read("EPUB/nav.xhtml")
        assert b"Body page 1" not in archive.read("EPUB/part1.xhtml")
        assert b"Body page 7" in archive.read("EPUB/part2.xhtml")
        assert "EPUB/illustration5.jpg" in archive.namelist()
    with pdf.open(output / "night_searchable.pdf") as doc:
        assert doc.get_toc() == [[1, "The Lantern", 3], [1, "The River", 7]]
    assert "Body page 2" not in (output / "night.md").read_text()


@pytest.mark.skipif(not os.getenv("SCANBOOK_RUN_OCR"), reason="requires English traineddata")
def test_scan_and_resume(source):
    path = source.with_name("scan.pdf")
    with pdf.open(source) as original, pdf.open() as scan:
        for page in original:
            out = scan.new_page(width=360, height=240)
            out.insert_image(out.rect, pixmap=page.get_pixmap(dpi=200))
        scan.save(path)
    calls = []
    kwargs = {"language": "eng", "workers": 2, "progress": lambda i, total: calls.append(i)}
    md, searchable, _ = convert(path, **kwargs)
    assert calls == [1, 2]
    assert "reader" in md.read_text().lower()
    with pdf.open(path) as src, pdf.open(searchable) as result:
        for a, b in zip(src, result):
            assert b.search_for("reader")
            assert a.get_pixmap().digest == b.get_pixmap().digest
    calls.clear()
    md, searchable, epub = convert(
        path,
        force=True,
        review=True,
        config={"corrections": {"all": {"reader": "visitor"}}},
        **kwargs,
    )
    assert not calls
    assert "visitor" in md.read_text()
    assert "reader\tvisitor" in (path.parent / "scan.review.tsv").read_text()
    with pdf.open(searchable) as result:
        assert result[0].search_for("visitor")
    with ZipFile(epub) as archive:
        assert b"visitor" in archive.read("EPUB/part1.xhtml")
    from contextlib import closing

    from scanbook_ocr.studio import Studio

    md.write_text("manual draft")
    with closing(Studio(path, "eng", 200, None)) as studio:
        convert(path, review=True, _proofreader=studio, **kwargs)
        assert studio.freq["reader"] > 0 or any(i["raw"] == "reader" for i in studio.items)
    assert md.read_text() == "manual draft"
    assert not calls
