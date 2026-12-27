import os
from xml.etree import ElementTree
from zipfile import ZipFile

import pymupdf as pdf
import pytest

from scanbook_ocr import convert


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
    ],
)
def test_invalid_settings(source, options):
    with pytest.raises(ValueError):
        convert(source, **options)
    assert not source.with_suffix(".epub").exists()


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
    convert(path, force=True, **kwargs)
    assert not calls
