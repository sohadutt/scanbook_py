"""Coordinate page selection, OCR, proofreading and edition publishing."""

import csv
import json
import re
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import pymupdf as pdf

from .activity import log, track
from .layout import make_layer, overlay, paragraphs, parse, template
from .proofread import correct, rules_for_book
from .reader import write_epub
from .recognize import model_dir, scan


def validate(config, count):
    """Check book settings and page references before running OCR."""
    allowed = {
        "title",
        "chapters",
        "illustrations",
        "contents",
        "start",
        "cover",
        "locale",
        "corrections",
    }
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError("Invalid book configuration keys")
    for key in ("chapters", "illustrations", "contents"):
        if key in config and not isinstance(config[key], list):
            raise ValueError(f"{key} must be an array")
    for key in ("title", "locale"):
        if key in config and (not isinstance(config[key], str) or not config[key].strip()):
            raise ValueError(f"{key} must be a non-empty string")
    chapters = config.get("chapters", [])
    numbers = [
        config.get("start", 1),
        *config.get("illustrations", []),
        *config.get("contents", []),
    ]
    seen = set()
    for index, item in enumerate(chapters, 1):
        if not isinstance(item, dict) or not {"page", "title"} <= item.keys():
            raise ValueError(f"Chapter {index} requires page and title")
        if item.keys() - {"page", "title", "author", "printed", "centered"}:
            raise ValueError(f"Unknown field in chapter {index}")
        if not isinstance(item.get("author", ""), str) or type(item.get("centered", False)) != bool:
            raise ValueError(f"Chapter {index} requires a string author and boolean centered flag")
        n = item["page"]
        if (
            type(n) is not int
            or n in seen
            or not isinstance(item["title"], str)
            or not item["title"].strip()
        ):
            raise ValueError("Chapters need a unique page and non-empty title")
        seen.add(n)
        numbers.append(n)
    if any(type(n) != int or not 1 <= n <= count for n in numbers):
        raise ValueError(f"Page numbers must be integers from 1 to {count}")
    if "cover" in config:
        crop = config["cover"]
        if (
            not isinstance(crop, list)
            or len(crop) != 4
            or any(type(v) not in (float, int) for v in crop)
        ):
            raise ValueError("Cover must contain four numbers")
        x, y, r, b = config["cover"]
        if not (0 <= x < r <= 1 and 0 <= y < b <= 1):
            raise ValueError("Expected normalized cover crop [left,top,right,bottom]")


def convert(
    source,
    *,
    output=None,
    config=None,
    language="ben",
    workers=4,
    dpi=200,
    cache=None,
    tessdata=None,
    force=False,
    ocr="auto",
    progress=None,
    review=False,
    _proofreader=None,
):
    """Return paths to the Markdown, searchable PDF and EPUB editions."""
    source = Path(source).resolve()
    dest = Path(output or source.parent).resolve()
    dest.mkdir(exist_ok=True, parents=True)
    targets = [dest / (source.stem + suffix) for suffix in (".md", "_searchable.pdf", ".epub")]
    if review:
        targets.append(dest / (source.stem + ".review.tsv"))
    existing = next((target for target in targets if target.exists()), None)
    resume = existing is not None and not force
    log.info("Source %s, output %s, resume=%s", source, dest, resume)
    if resume and _proofreader is None:
        raise FileExistsError(f"{existing} already exists; use --force to replace it")
    if (
        workers < 1
        or workers > 32
        or not 72 <= dpi <= 600
        or ocr not in {"auto", "always", "never"}
    ):
        raise ValueError("Expected 1–32 workers, 72–600 DPI and OCR auto/always/never")
    config = {} if config is None else config
    directory = Path(tessdata or model_dir())
    with ExitStack() as stack:
        doc = stack.enter_context(pdf.open(source))
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("An unlocked, nonempty PDF is required")
        validate(config, len(doc))
        rules = rules_for_book(config, len(doc))
        bengali = "ben" in language.split("+")
        tmp = Path(stack.enter_context(TemporaryDirectory(dir=dest)))
        mdfile, pdffile, epubfile = [tmp / t.name for t in targets[:3]]
        writer = None
        if review and not resume:
            report = stack.enter_context(
                (tmp / targets[3].name).open("w", encoding="utf8", newline="")
            )
            writer = csv.writer(report, dialect="excel-tab")
            writer.writerow(["page", "confidence", "original", "output", "original line"])
        title = config.get("title") or doc.metadata.get("title") or source.stem
        locale = config.get("locale", {"ben": "bn", "eng": "en"}.get(language.split("+")[0], "und"))
        chapters = {c["page"]: c for c in config.get("chapters", [])}
        if "chapters" not in config:
            for _, name, n in doc.get_toc():
                if 1 <= n <= len(doc):
                    chapters.setdefault(n, {"page": n, "title": name})
        illustrations = set(config.get("illustrations", []))
        contents = set(config.get("contents", []))
        needed = []
        for n, page in enumerate(track(doc, "Checking pages", len(doc)), 1):
            if n in illustrations or ocr == "never":
                continue
            if ocr == "always" or (
                page.get_images() and sum(c.isalpha() for c in page.get_text()) < 100
            ):
                needed.append(n)
        log.info(
            "Selected %d/%d pages for OCR; %d illustrations",
            len(needed),
            len(doc),
            len(illustrations),
        )
        if needed:
            folder = scan(
                source,
                needed,
                language=language,
                directory=directory,
                dpi=dpi,
                workers=workers,
                cache=Path(cache or dest / ".scanbook"),
                progress=progress,
            )
            if not resume:
                layers = stack.enter_context(template(directory, language))
            edits_file = dest / f"{source.stem}.edits.json"
            saved = json.loads(edits_file.read_text(encoding="utf8")) if edits_file.exists() else {}
            if not isinstance(saved, dict) or saved.get("scan", folder.name) != folder.name:
                raise ValueError(
                    f"{edits_file} belongs to a different OCR run; choose another output directory"
                )
            edits = saved.get("words", {})
            if not isinstance(edits, dict) or any(not isinstance(v, str) for v in edits.values()):
                raise ValueError(f"Invalid word edits in {edits_file}")
            if _proofreader is not None:
                _proofreader.start(edits_file, folder, edits)
            log.info("Loaded %d saved approvals; %d correction groups", len(edits), len(rules))
        needed = set(needed)
        md = ["# " + title]
        if chapters:
            md.append("## সূচি" if locale == "bn" else "## Contents")
            rows = []
            for n, c in sorted(chapters.items()):
                if n in contents:
                    continue
                row = f"- [{c['title']}](#page-{n})"
                if c.get("author"):
                    row += " — " + c["author"]
                if c.get("printed"):
                    row += " · " + str(c["printed"])
                rows.append(row)
            md.append("\n".join(rows))
        sections = []
        overlays = {}
        stage = "Loading review" if resume else "Preparing pages"
        for n, page in enumerate(track(doc, stage, len(doc)), 1):
            log.debug(
                "Page %d: ocr=%s illustration=%s contents=%s",
                n,
                n in needed,
                n in illustrations,
                n in contents,
            )
            chapter = chapters.get(n)
            md.append(f"<!-- PDF page {n} -->")
            if n in needed:
                width, height, lines = parse(folder / f"{n}.tsv", chapter)
                lines = correct(lines, n, rules, bengali, writer, edits, _proofreader)
                if resume:
                    continue
                if lines:
                    overlays[n] = make_layer(layers, width, height, lines)
                body = list(paragraphs(height, lines))
            elif resume:
                continue
            else:
                body = [
                    " ".join(b[4].split()) for b in page.get_text("blocks", sort=True) if b[6] == 0
                ]
            if n in contents:
                continue
            if chapter:
                md.extend([f'<a id="page-{n}"></a>', "## " + chapter["title"]])
                if chapter.get("author"):
                    md.append("**" + chapter["author"] + "**")
            picture = n in illustrations or not body
            if picture:
                md.append(f"[PDF {n}]({quote(pdffile.name)}#page={n})")
            else:
                md.extend(re.sub(r"^([>#*+-]) ", r"\\\1 ", text) for text in body)
            if n >= config.get("start", 1):
                if chapter or not sections or (not chapters and n % 25 == 1):
                    name = (
                        chapter["title"] if chapter else title if not sections else f"{title} · {n}"
                    )
                    sections.append((name, (chapter or {}).get("author"), []))
                sections[-1][2].extend([n] if picture else body)
        if resume:
            log.info("Review loaded; existing exports unchanged")
            return tuple(targets[:3])
        if not sections:
            raise ValueError("No pages selected for EPUB")
        if config.get("chapters"):
            doc.set_toc([[1, c["title"], n] for n, c in sorted(chapters.items())])
        doc.set_metadata({**doc.metadata, "title": title})
        write_epub(epubfile, doc, title, locale, sections, config.get("cover"))
        for n, number in track(overlays.items(), "Adding PDF text", len(overlays)):
            overlay(doc[n - 1], layers, number)
        mdfile.write_text("\n\n".join(md) + "\n", encoding="utf8")
        log.info("Saving searchable PDF")
        doc.save(pdffile, garbage=3, deflate=True)
        if review:
            report.close()
        for target in targets:
            (tmp / target.name).replace(target)
            log.info("Published %s (%d bytes)", target, target.stat().st_size)
    return tuple(targets[:3])
