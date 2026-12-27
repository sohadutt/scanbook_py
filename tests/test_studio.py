import json
from contextlib import closing

import pymupdf as pdf
import pytest
from PIL import Image

from scanbook_ocr.layout import Line
from scanbook_ocr.proofread import correct
from scanbook_ocr.studio import Studio, Vocabulary, enhance


def test_vocabulary_context_and_retry_votes(tmp_path):
    model = Vocabulary()
    for _ in range(2):
        model.learn([(0, 40, "একটি", 94), (45, 40, "গল্প", 94)])
    extra = tmp_path / "words.txt"
    extra.write_text("গল্পের\nগল্পটি\n", encoding="utf8")
    model.build(extra)
    choices = model.suggest(["একটি", "গলপ।"], 1, ["গল্প", "গল্প", "Wrong"])
    assert choices == [{"text": "গল্প।", "ocr": 2, "known": True, "context": 2}]
    assert model.suggest(["গল্পটী"], 0, [])[0]["text"] == "গল্পটি"
    assert model.suggest(["গল্প"], 0, ["গল্প", "গল্প"]) == []


def test_scan_preview_and_persistent_approval(tmp_path):
    source = tmp_path / "book.pdf"
    with pdf.open() as doc:
        doc.new_page(width=150, height=100).insert_text((10, 20), "word word")
        doc.save(source)
    edits = tmp_path / "book.edits.json"

    def example():
        return Line(("1", "1"), 10, 10, 60, 12, [(10, 25, "w0rd", 25), (38, 25, "w0rd", 40)])

    with closing(Studio(source, "eng", 72, None)) as studio:
        studio.start(edits, tmp_path, {})
        correct([example()], 1, {}, False, observer=studio)
        item = studio.items[0]
        assert studio.preview(item).startswith(b"\x89PNG")
        assert isinstance(enhance(studio.crop(item)), Image.Image)
        studio.db.execute("INSERT INTO retry VALUES (?,?)", (item["key"], '["word","word"]'))
        assert studio.pending_retries() == studio.items[1:]
        assert studio.retry_progress == {"done": 1, "total": 2, "failed": 0}
        studio.freq["word"] = 2
        assert studio.retry(item) == ["word", "word"]
        assert studio.priority() == [0]
        with pytest.raises(ValueError):
            studio.approve({"-1": "word"})
        assert not edits.exists()
        studio.approve({"0": "word"})
        assert studio.priority() == []
    saved = json.loads(edits.read_text())
    assert saved["scan"] == tmp_path.name
    assert correct([example()], 1, {}, False, edits=saved["words"])[0].text == "word w0rd"
    assert correct([example()], 2, {}, False, edits=saved["words"])[0].text == "w0rd w0rd"
