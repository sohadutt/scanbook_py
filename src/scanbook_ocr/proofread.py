"""Correct OCR tokens before producing any of the three editions."""

import re
from unicodedata import normalize

BENGALI = {
    "কিন্ু": "কিন্তু",
    "অজন্র": "অজস্র",
    "অস্ধকার": "অন্ধকার",
    "অদ্ধকার": "অন্ধকার",
    "জায়গ্গা": "জায়গা",
}
PUNCTUATION = """‘’“”"'()[]{}«».,:;!?…।৷"""


def rules_for_book(config, count):
    """Validate and normalize the book's global and page-specific spelling rules."""
    rules = config.get("corrections", {})
    if type(rules) is not dict:
        raise ValueError("corrections must map 'all' or page numbers to word replacements")
    result = {}
    for page, pairs in rules.items():
        if page != "all" and not (
            isinstance(page, str)
            and page.isdecimal()
            and 1 <= int(page) <= count
            and str(int(page)) == page
        ):
            raise ValueError(f"Invalid corrections page: {page}")
        if type(pairs) is not dict:
            raise ValueError(f"Expected a corrections object for {page}")
        result[page] = {}
        for old, new in pairs.items():
            if (
                not isinstance(old, str)
                or old.split() != [old]
                or not isinstance(new, str)
                or new != " ".join(new.split())
            ):
                raise ValueError("Each correction needs one OCR token and a replacement string")
            result[page][normalize("NFC", old)] = new
    return result


def replace_token(raw, rules, bengali):
    """Prefer explicit replacements over cleanup and return whether a rule matched."""
    token = normalize("NFC", raw)
    if bengali:
        cleaned = token.replace("৷", "।").replace("”*", "”").replace("*“", "“")
        cleaned = re.sub(r"(?<=[\u0980-\u09ff])-_+$", "—", cleaned)
    else:
        cleaned = raw
    core = normalize("NFC", cleaned).strip(PUNCTUATION)
    for pairs in rules:
        if token in pairs:
            return pairs[token], True
        if core and core in pairs:
            value = normalize("NFC", cleaned).replace(core, pairs[core], 1) if pairs[core] else ""
            return value, True
    if bengali and core in BENGALI:
        return cleaned.replace(core, BENGALI[core], 1), False
    return cleaned, False


def correct(lines, page, rules, bengali, review=None, edits=None, observer=None):
    """Apply edits and preserve approved short lines through the layout noise filter."""
    edits = edits or {}
    mappings = (rules.get(str(page), {}), rules.get("all", {}))
    for line in lines:
        if line.heading:
            continue
        words = []
        for index, (x, width, raw, confidence) in enumerate(line.words):
            text, reviewed = replace_token(raw, mappings, bengali)
            key = f"{page}:{line.y}:{x}:{index}:{raw}"
            if key in edits:
                text, reviewed = edits[key], True
            if observer is not None and (confidence < 60 or raw != text or key in edits):
                observer.flag(page, line, index, key, text, reviewed)
            if review is not None and (confidence < 60 or raw != text or key in edits):
                review.writerow([page, round(confidence, 2), raw, text, line.text])
            if text:
                words.append((x, width, text, 100 if reviewed else confidence))
        line.words = words
        if observer is not None:
            observer.learn(words)
    return [line for line in lines if line.words]
