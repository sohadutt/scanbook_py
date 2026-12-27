from scanbook_ocr.layout import Line, paragraphs
from scanbook_ocr.proofread import correct, rules_for_book


def line(text, heading=False):
    words = [(i * 40, 35, word, 10) for i, word in enumerate(text.split())]
    return Line(("1", "1"), 0, 50, 400, 20, words, heading)


def test_bengali_cleanup():
    raw = "অজন্র জায়গ্গা৷ *“অদ্ধকার।”*"
    assert correct([line(raw)], 1, {}, True)[0].text == "অজস্র জায়গা। “অন্ধকার।”"
    assert correct([line(raw)], 1, {}, False)[0].text == raw
    assert correct([line("কী-_ a-_")], 1, {}, True)[0].text == "কী— a-_"


def test_exceptions_and_boundaries():
    config = {
        "corrections": {
            "all": {"ভুত": "ভূত", "কিনু": "কিন্তু", "noise": "", "ভূত": "other"},
            "2": {"কিনু": "কিনু", "ভুত!": "ভূত?"},
        }
    }
    rules = rules_for_book(config, 2)
    raw = "কিনু, “ভুত।” অদ্ভুত ভুত! noise"
    lines = correct([line(raw), line("noise"), line("ভুত", True)], 2, rules, True)
    assert [item.text for item in lines] == ["কিনু, “ভূত।” অদ্ভুত ভূত?", "ভুত"]
    assert lines[0].words[1][:2] == (40, 35)
    assert list(paragraphs(500, correct([line("ভুত")], 1, rules, True))) == ["ভূত"]
    assert correct([line("কিনু,")], 1, rules, True)[0].text == "কিন্তু,"
