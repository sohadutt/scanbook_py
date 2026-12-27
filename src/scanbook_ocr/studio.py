"""Local OCR review, alternative readings and a book-specific bigram model."""

import json
import sqlite3
from collections import Counter, defaultdict
from io import BytesIO
from itertools import pairwise
from unicodedata import normalize

import pymupdf as pdf
import tesserocr
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .activity import log
from .proofread import PUNCTUATION
from .recognize import atomic, image, model_dir


def core(word):
    """Normalize a vocabulary entry without surrounding punctuation."""
    return normalize("NFC", word.strip(PUNCTUATION))


def deletions(word):
    """Yield spellings obtained by deleting one code point."""
    for i in range(len(word)):
        yield word[:i] + word[i + 1 :]


class Vocabulary:
    """Index reliable words and adjacent pairs for contextual suggestions."""

    def __init__(self):
        self.freq = Counter()
        self.pairs = Counter()
        self.index = defaultdict(set)

    def learn(self, words):
        """Count confident words without pairing across uncertain readings."""
        tokens = [core(w) if score >= 85 else "" for _, _, w, score in words]
        self.freq.update(w for w in tokens if any(c.isalpha() for c in w))
        self.pairs.update((a, b) for a, b in pairwise(tokens) if a and b)

    def build(self, dictionary=None):
        """Add optional vocabulary and index recurring words for approximate matching."""
        if dictionary:
            for word in dictionary.read_text(encoding="utf8").split():
                self.freq[core(word)] += 2
        for word, count in self.freq.items():
            if count >= 2 and 2 <= len(word) <= 32:
                for fragment in deletions(word):
                    self.index[fragment].add(word)
        log.info("Vocabulary: %d words, %d adjacent pairs", len(self.freq), len(self.pairs))

    def suggest(self, words, i, retries):
        """Rank plausible readings and preserve the source punctuation."""
        token = words[i]
        original = core(token)
        left = core(words[i - 1]) if i else ""
        right = core(words[i + 1]) if i + 1 < len(words) else ""
        votes = Counter(core(w) for w in retries if core(w))
        if any("\u0980" <= c <= "\u09ff" for c in original):
            votes = Counter(
                {w: v for w, v in votes.items() if any("\u0980" <= c <= "\u09ff" for c in w)}
            )
        choices = set(votes)
        if 3 <= len(original) <= 32 and any(c.isalpha() for c in original):
            choices.update(self.index.get(original, ()))
            for j, fragment in enumerate(deletions(original)):
                if self.freq[fragment] >= 2:
                    choices.add(fragment)
                for word in self.index.get(fragment, ()):
                    if word[:j] + word[j + 1 :] == fragment:
                        choices.add(word)
        choices.discard(original)
        choices.discard("")
        if votes[original] >= 2 and self.freq[original] >= 2:
            return []

        def rank(word):
            """Weight OCR votes and observed neighboring words."""
            context = self.pairs[left, word] + self.pairs[word, right]
            return (votes[word] + min(context, 2), votes[word], self.freq[word], word)

        result = []
        for word in sorted(choices, key=rank, reverse=True)[:5]:
            value = normalize("NFC", token).replace(original, word, 1) if original else word
            result.append(
                {
                    "text": value,
                    "ocr": votes[word],
                    "known": self.freq[word] >= 2,
                    "context": self.pairs[left, word] + self.pairs[word, right],
                }
            )
        return result


def enhance(crop):
    """Estimate a small baseline tilt by maximizing horizontal ink concentration."""
    crop = ImageOps.autocontrast(crop)
    sample = ImageOps.contain(crop, (320, 80))

    def score(angle):
        rotated = sample.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        rows = rotated.resize((1, sample.height), Image.Resampling.BOX)
        return sum((255 - v) ** 2 for v in rows.tobytes())

    angle = max((0, -1, 1, -2, 2), key=score)
    clean = crop.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    clean = ImageOps.contain(clean, (1400, 100), Image.Resampling.LANCZOS)
    clean = clean.filter(ImageFilter.MedianFilter(3))
    return ImageOps.expand(clean, 12, 255)


class Studio(Vocabulary):
    """Manage scan previews, cached retries and occurrence-specific approvals."""

    def __init__(self, source, language, dpi, tessdata):
        super().__init__()
        self.doc = pdf.open(source)
        self.dpi = dpi
        self.language = language
        self.directory = tessdata or model_dir()
        self.items = []
        self.engine = self.db = self.page = None

    def start(self, path, folder, edits):
        """Bind saved edits and retry results to the current scan identity."""
        self.path, self.scan, self.edits = path, folder.name, edits
        self.db = sqlite3.connect(folder / "retries-v1.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS retry (id TEXT PRIMARY KEY, readings TEXT)")

    def close(self):
        """Release OCR, cache and document handles."""
        if self.engine:
            self.engine.End()
        if self.db:
            self.db.close()
        self.doc.close()

    def flag(self, page, line, index, key, text, reviewed):
        """Capture the original line and location before corrections alter it."""
        x, w, raw, confidence = line.words[index]
        self.items.append(
            {
                "page": page,
                "box": (x, line.y, w, line.height),
                "line": (line.x, line.y, line.width, line.height),
                "words": [t[2] for t in line.words],
                "index": index,
                "key": key,
                "text": text,
                "raw": raw,
                "score": round(confidence, 1),
                "done": reviewed,
            }
        )

    def crop(self, item, line=False):
        """Extract a word or highlight its position on the printed line."""
        page = item["page"]
        if page != self.page:
            self.bitmap = image(self.doc[page - 1], self.dpi)
            self.page = page
        x, y, w, h = item["line" if line else "box"]
        pad = 10 if line else 2
        left, top = max(0, x - pad), max(0, y - pad)
        result = self.bitmap.crop(
            (left, top, min(x + w + pad, self.bitmap.width), min(y + h + pad, self.bitmap.height))
        )
        if line:
            result = result.convert("RGB")
            x, y, w, h = item["box"]
            ImageDraw.Draw(result).rectangle(
                (x - left - 2, y - top - 2, x - left + w + 2, y - top + h + 2),
                outline="#d04914",
                width=2,
            )
        return result

    def retry(self, item):
        """Cache two readings from enhanced versions of a word crop."""
        key = item["key"]
        saved = self.db.execute("SELECT readings FROM retry WHERE id=?", (key,)).fetchone()
        if saved:
            return json.loads(saved[0])
        if self.engine is None:
            self.engine = tesserocr.PyTessBaseAPI(
                path=str(self.directory), lang=self.language, psm=tesserocr.PSM.SINGLE_WORD
            )
        clean = enhance(self.crop(item))
        readings = []
        for version in (clean, clean.point(lambda v: 255 if v > 155 else 0)):
            self.engine.SetImage(version)
            word = self.engine.GetUTF8Text().strip()
            if len(word.split()) == 1:
                readings.append(word)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO retry VALUES (?,?)", (key, json.dumps(readings)))
        log.debug("Retry page=%d box=%s readings=%d", item["page"], item["box"], len(readings))
        return readings

    def pending_retries(self):
        """Exclude cached results and approved words from the background queue."""
        cached = {row[0] for row in self.db.execute("SELECT id FROM retry")}
        outstanding = [item for item in self.items if not item["done"]]
        pending = [item for item in outstanding if item["key"] not in cached]
        total = len(outstanding)
        self.retry_progress = {"done": total - len(pending), "total": total, "failed": 0}
        log.info(
            "Review: %d flagged, %d outstanding, %d uncached", len(self.items), total, len(pending)
        )
        return pending

    def preview(self, item):
        """Encode the highlighted scan line as PNG bytes."""
        buffer = BytesIO()
        self.crop(item, line=True).save(buffer, "PNG")
        return buffer.getvalue()

    def priority(self):
        """Flag disagreements backed by both retries and the vocabulary."""
        readings = dict(self.db.execute("SELECT id, readings FROM retry"))
        result = []
        for i, item in enumerate(self.items):
            if item["done"] or item["key"] not in readings or item["raw"] != item["text"]:
                continue
            original = core(item["raw"])
            if not any(c.isalpha() for c in original) or original.endswith(("-", "—")):
                continue
            votes = [core(word) for word in json.loads(readings[item["key"]])]
            if (
                len(votes) == 2
                and votes[0] == votes[1]
                and votes[0] != original
                and self.freq[votes[0]] >= 2
            ):
                result.append(i)
        return result

    def approve(self, changes):
        """Persist validated approvals without recording text in the activity log."""
        updated = self.edits.copy()
        for number, text in changes.items():
            if not number.isdecimal() or int(number) >= len(self.items):
                raise ValueError("Unknown word")
            if not isinstance(text, str) or len(text) > 500 or any(ord(c) < 32 for c in text):
                raise ValueError("Expected a short, single-line replacement")
            updated[self.items[int(number)]["key"]] = text.strip()
        data = json.dumps({"scan": self.scan, "words": updated}, ensure_ascii=False, indent=2)
        atomic(self.path, data.encode())
        log.info("Saved %d approvals (%d total) to %s", len(changes), len(updated), self.path)
        self.edits = updated
        for number, text in changes.items():
            self.items[int(number)].update(text=text.strip(), done=True)
