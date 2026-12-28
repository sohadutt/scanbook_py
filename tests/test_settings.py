import json
import sys

import pymupdf as pdf

from scanbook_ocr import settings
from scanbook_ocr.cli import main
from scanbook_ocr.layout import parse


def test_cli_generates_and_preserves_book_settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "books" / "sample.pdf"
    path.parent.mkdir()
    with pdf.open() as doc:
        doc.new_page()
        doc.new_page()
        doc.set_metadata({"title": "গল্প"})
        doc.set_toc([[1, "Opening", 1], [2, "Duplicate", 1], [1, "End", 2]])
        doc.save(path)
    monkeypatch.setattr(sys, "argv", ["scanbook", "config"])
    main()
    sidecar = path.with_suffix(".json")
    data = json.loads(sidecar.read_text())
    assert data["title"] == "গল্প"
    assert data["chapters"] == [{"title": "Opening", "page": 1}, {"title": "End", "page": 2}]
    sidecar.write_text('{"title":"Custom"}')
    monkeypatch.setattr(sys, "argv", ["scanbook", "config", "1"])
    main()
    assert sidecar.read_text() == '{"title":"Custom"}'


def test_cached_heading_detection_preserves_body(tmp_path, monkeypatch):
    model = tmp_path / "ben.traineddata"
    model.touch()
    monkeypatch.setattr(settings, "cache_folder", lambda *args: tmp_path)
    rows = ["1\t1\t0\t0\t0\t0\t0\t0\t1000\t1000\t-1\t"]
    for i, (y, x, text) in enumerate(
        [(90, 350, "Title"), (140, 350, "Author"), (175, 50, "First paragraph")], 1
    ):
        width = 1000 - 2 * x
        position = f"1\t1\t1\t{i}\t1\t{x}\t{y}\t{width}\t20"
        rows.extend([f"4\t{position}\t-1\t", f"5\t{position}\t95\t{text}"])
    for n in [2, 3, 4]:
        (tmp_path / f"{n}.tsv").write_text("\n".join(rows))
    options = {"cache": tmp_path, "tessdata": tmp_path}
    chapters = settings.detected_chapters(tmp_path / "sample.pdf", 4, options)
    assert [c["page"] for c in chapters] == [2, 3, 4]
    _, _, lines = parse(tmp_path / "2.tsv", {**chapters[0], "title": "Corrected", "centered": True})
    assert [line.text for line in lines] == ["Corrected", "Author", "First paragraph"]
    assert not lines[2].heading
