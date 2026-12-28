"""Discover local editions and isolate the active review from other books."""

import argparse
import hashlib
import json
import re
import secrets
from tempfile import NamedTemporaryFile

import pymupdf as pdf

from .activity import log, track
from .cli import discover, review_defaults
from .convert import convert
from .settings import ensure_config, generate, save_config
from .studio import Studio

FORMATS = {"epub": ".epub", "markdown": ".md", "pdf": "_searchable.pdf", "report": ".review.tsv"}


def book_id(path):
    """Keep browser identifiers stable when more files appear in the folder."""
    return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:24]


class Library:
    """Expose only discovered PDFs and their own generated editions."""

    def __init__(self, root, options, dictionary):
        self.root = root.resolve()
        self.options = options
        self.dictionary = dictionary
        self.initial = options["source"]
        self.active = self.studio = self.token = self.retries = None
        self.refresh()

    def refresh(self):
        """Include explicitly selected PDFs outside the default library."""
        self.books = {book_id(p): p.resolve() for p in discover(self.root)}
        if self.initial:
            self.books[book_id(self.initial)] = self.initial.resolve()

    def add(self, name, stream, size):
        """Validate a local upload in a temporary file before creating a new book."""
        stem = re.sub(r"[^\w .()\-\u0980-\u09ff]", "_", name[:-4]).strip(" .")
        if not name.lower().endswith(".pdf") or not stem or stem.lower().endswith("_searchable"):
            raise ValueError("Select a source PDF with a valid filename.")
        if not 0 < size <= 1_000_000_000:
            raise ValueError("Choose a PDF up to 1 GB.")
        folder = self.root / stem
        target = folder / f"{stem}.pdf"
        if folder.exists():
            raise ValueError("This book folder already exists. Rename the PDF before importing.")
        with NamedTemporaryFile(dir=self.root) as tmp:
            while size:
                chunk = stream.read(min(size, 1024 * 1024))
                if not chunk:
                    raise ValueError("Incomplete PDF upload")
                tmp.write(chunk)
                size -= len(chunk)
            tmp.flush()
            with pdf.open(tmp.name) as doc:
                if not doc.is_pdf or doc.needs_pass or not len(doc):
                    raise ValueError("Select an unlocked PDF with at least one page.")
            folder.mkdir(mode=0o700)
            target.hardlink_to(tmp.name)
            ensure_config(target, self.options)
        self.refresh()
        log.info("Imported %s", target)
        return book_id(target)

    def settings(self, key):
        """Resolve paths separately so one book cannot inherit another's edits."""
        source = self.books[key]
        if self.initial and self.initial.resolve() == source:
            return dict(self.options)
        args = argparse.Namespace(**self.options)
        args.source = source
        args.output = args.config = args.cache = None
        args.force = False
        review_defaults(args)
        if args.config:
            args.config = json.loads(args.config.read_text(encoding="utf8"))
        return vars(args)

    def configuration(self, key):
        """Return a JSON editor draft and a revision for stale-write detection."""
        source = self.books[key]
        path = source.with_suffix(".json")
        if not path.exists():
            return {
                "text": json.dumps(
                    generate(source, self.settings(key)), ensure_ascii=False, indent=2
                ),
                "revision": None,
            }
        data = path.read_bytes()
        return {"text": data.decode("utf8"), "revision": hashlib.sha256(data).hexdigest()}

    def update_config(self, key, payload):
        """Reject concurrent changes and make the next review reload the new settings."""
        if not isinstance(payload, dict) or "config" not in payload or "revision" not in payload:
            raise ValueError("Expected a configuration and its revision")
        if self.configuration(key)["revision"] != payload["revision"]:
            raise ValueError("Settings changed elsewhere. Close and reopen the editor.")
        source = self.books[key]
        save_config(source, payload["config"], create=payload["revision"] is None)
        if self.initial and source == self.initial.resolve():
            self.options["config"] = payload["config"]
        if self.active == key:
            self.close()
        return self.configuration(key)

    def exports(self, key, options):
        """Restrict downloads to known edition files in the output folder."""
        stem = self.books[key].stem
        result = {}
        for name, suffix in FORMATS.items():
            path = options["output"] / (stem + suffix)
            if path.is_file() and not path.is_symlink():
                result[name] = path
        return result

    def catalog(self):
        """Read book metadata without running OCR or creating any output."""
        self.refresh()
        entries = []
        for key, path in self.books.items():
            entry = {
                "id": key,
                "title": path.stem.replace("_", " "),
                "file": path.name,
                "folder": path.parent.name,
                "exports": [],
                "saved": False,
                "configured": path.with_suffix(".json").is_file(),
            }
            try:
                options = self.settings(key)
                config = options["config"] if options["config"] is not None else {}
                if not isinstance(config, dict):
                    raise TypeError("Expected a JSON object for book settings")
                entry["title"] = config.get("title") or entry["title"]
                entry["exports"] = list(self.exports(key, options))
                entry["saved"] = (options["output"] / f"{path.stem}.edits.json").is_file()
                entry["size"] = path.stat().st_size
                with pdf.open(path) as doc:
                    if doc.needs_pass or not doc.is_pdf or not len(doc):
                        raise ValueError("An unlocked PDF with at least one page is required")
                    entry["pages"] = len(doc)
            except (OSError, ValueError, RuntimeError, TypeError) as exc:
                entry["error"] = str(exc)
            entries.append(entry)
        return entries

    def cover(self, key):
        """Render a small first-page thumbnail with the configured cover crop."""
        with pdf.open(self.books[key]) as doc:
            page = doc[0]
            rect = page.rect
            crop = (self.settings(key)["config"] or {}).get("cover")
            if isinstance(crop, list) and len(crop) == 4:
                rect = (
                    pdf.Rect(*(v * s for v, s in zip(crop, (rect.width, rect.height) * 2))) & rect
                )
            scale = min(300 / rect.width, 380 / rect.height, 2)
            return page.get_pixmap(matrix=pdf.Matrix(scale, scale), clip=rect).tobytes("jpeg")

    def open(self, key, *, rebuild=False):
        """Prepare one book and replace the previous session only after success."""
        options = self.settings(key)
        if options["config"] is None:
            options["config"] = ensure_config(self.books[key], options)
        if rebuild:
            options["force"] = True
        log.info("Opening book %s", self.books[key])
        studio = Studio(*(options[k] for k in ("source", "language", "dpi", "tessdata")))
        try:
            convert(**options, _proofreader=studio)
            studio.build(self.dictionary)
            pending = studio.pending_retries() if studio.items else []
            if not studio.items:
                studio.retry_progress = {"done": 0, "total": 0, "failed": 0}
        except BaseException:
            studio.close()
            raise
        self.close()
        self.active, self.studio, self.current = key, studio, options
        self.token = secrets.token_urlsafe(16)
        self.retries = track(pending, "Retrying OCR", len(pending), "word")
        return self.token

    def retry_next(self):
        """Process one word between HTTP requests on the MuPDF owner thread."""
        if self.retries is None:
            return
        item = next(self.retries, None)
        if item is None:
            log.info("Retry results: %s", self.studio.retry_progress)
            self.retries = None
            return
        try:
            if not item["done"]:
                self.studio.retry(item)
        except (RuntimeError, ValueError, OSError) as exc:
            self.studio.retry_progress["failed"] += 1
            log.warning("Retry failed on page %d: %s", item["page"], type(exc).__name__)
        self.studio.retry_progress["done"] += 1

    def rebuild(self):
        """Publish the active edition after an explicit save."""
        convert(**{**self.current, "force": True})

    def close(self):
        """Release the active retry queue and scan resources."""
        if self.retries is not None:
            self.retries.close()
        if self.studio:
            self.studio.close()
        self.retries = self.studio = self.token = self.active = None
