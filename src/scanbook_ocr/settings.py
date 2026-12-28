"""Generate, validate and persist portable JSON settings beside each source PDF."""

import json
from pathlib import Path

import pymupdf as pdf

from .activity import log
from .convert import validate
from .layout import heading_pair, parse
from .proofread import rules_for_book
from .recognize import atomic, cache_folder, model_dir


def detected_chapters(source, count, options):
    """Suggest recurring chapter openings only from a matching local OCR cache."""
    language = options.get("language", "ben")
    directory = Path(options.get("tessdata") or model_dir())
    cache = options.get("cache")
    if (
        not cache
        or not Path(cache).is_dir()
        or not all((directory / f"{code}.traineddata").is_file() for code in language.split("+"))
    ):
        return []
    folder = cache_folder(source, language, directory, options.get("dpi", 200), Path(cache))
    candidates = []
    for page in range(2, count + 1):
        path = folder / f"{page}.tsv"
        if not path.is_file():
            continue
        width, height, lines = parse(path, None)
        if heading_pair(width, height, lines):
            candidates.append({"page": page, "title": lines[0].text, "author": lines[1].text})
    return candidates if len(candidates) >= 3 else []


def generate(source, options):
    """Prefer PDF metadata and bookmarks, supplementing them with cached headings."""
    with pdf.open(source) as doc:
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("An unlocked, nonempty PDF is required")
        title = (
            (doc.metadata.get("title") or "").strip()
            or source.stem.replace("_", " ").strip()
            or source.stem
        )
        language = options.get("language", "ben").split("+")[0]
        config = {
            "title": title,
            "locale": {"ben": "bn", "eng": "en"}.get(language, "und"),
            "start": 1,
            "contents": [],
            "illustrations": [],
        }
        chapters = {}
        for _, name, page in doc.get_toc():
            if 1 <= page <= len(doc) and name.strip():
                chapters.setdefault(page, {"page": page, "title": name.strip()})
        for chapter in detected_chapters(source, len(doc), options):
            chapters.setdefault(chapter["page"], chapter)
        config["chapters"] = [chapters[n] for n in sorted(chapters)]
        return config


def save_config(source, config, *, create=False):
    """Validate all fields before writing and never replace a file during generation."""
    path = source.with_suffix(".json")
    with pdf.open(source) as doc:
        validate(config, len(doc))
        rules_for_book(config, len(doc))
        if all(
            n in config.get("contents", []) for n in range(config.get("start", 1), len(doc) + 1)
        ):
            raise ValueError("At least one page must remain in the EPUB")
    data = (json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    if create:
        with path.open("xb") as stream:
            stream.write(data)
    else:
        atomic(path, data)
    log.info("Saved book settings %s (%d chapters)", path, len(config.get("chapters", [])))


def ensure_config(source, options):
    """Reuse the existing sidecar verbatim or generate it once."""
    path = source.with_suffix(".json")
    if not path.exists():
        config = generate(source, options)
        try:
            save_config(source, config, create=True)
            return config
        except FileExistsError:
            pass
    return json.loads(path.read_text(encoding="utf8"))
