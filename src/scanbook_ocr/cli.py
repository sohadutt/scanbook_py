"""Discover books and launch conversion or local review."""

import argparse
import json
import sys
from pathlib import Path

from scanbook_ocr import convert
from scanbook_ocr.activity import log, session


def discover(root):
    """Find source PDFs here and in one folder per book, skipping generated PDFs."""
    folders = [root, *(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))]
    return sorted(
        (
            p
            for folder in folders
            for p in folder.iterdir()
            if p.is_file()
            and p.suffix.lower() == ".pdf"
            and not p.stem.lower().endswith("_searchable")
            and not p.name.startswith(".")
        ),
        key=lambda p: str(p).casefold(),
    )


def choose_book(source, listing):
    """Resolve a book name or ask for a selection when several PDFs match."""
    root = Path("books") if Path("books").is_dir() else Path(".")
    if source and source.is_dir():
        root = source
    books = discover(root)
    log.info("Discovered %d source PDFs under %s", len(books), root.resolve())
    if source and not source.is_dir():
        name = str(source).casefold()
        books = [p for p in books if name in (p.stem.casefold(), p.parent.name.casefold())]
    if not books:
        raise ValueError(f"No matching book in {root.resolve()}. Add a PDF or pass its path.")
    if len(books) == 1 and not listing:
        return books[0]
    for i, path in enumerate(books, 1):
        print(f"{i}. {path}", file=sys.stdout if listing else sys.stderr)
    if listing:
        return None
    if not sys.stdin.isatty():
        raise ValueError("Multiple books found. Run scanbook BOOK_NAME or pass a book directory.")
    try:
        choice = input("Book number: ").strip()
    except EOFError:
        choice = ""
    if not choice.isdecimal() or not 1 <= int(choice) <= len(books):
        raise ValueError("Select a book number from the list")
    return books[int(choice) - 1]


def review_defaults(args):
    """Resume the matching edition and use explicit paths in preference to discovery."""
    source = args.source.resolve()
    root = source.parent
    config = source.with_suffix(".json")
    if not args.config and config.is_file():
        args.config = config
    if not args.output:
        candidates = [root / "proof", root / "corrected", root / "output", root]
        saved = [p for p in candidates if (p / f"{source.stem}.edits.json").is_file()]
        if len(saved) > 1:
            raise ValueError(
                "Multiple saved editions found. Select one with -o: " + ", ".join(map(str, saved))
            )
        args.output = (
            saved[0]
            if saved
            else next(
                (p for p in candidates[:2] if (p / f"{source.stem}.epub").is_file()), root / "proof"
            )
        )
    if not args.cache:
        folders = [args.output, root / "output", root / "proof", root / "corrected", root]
        args.cache = next(
            (p / ".scanbook" for p in folders if (p / ".scanbook").is_dir()),
            root / "output/.scanbook",
        )
    args.review = True
    print(f"Book: {source}\nEdition: {args.output}", file=sys.stderr)


def main():
    """Parse command-line options and report errors without hiding the log location."""
    parser = argparse.ArgumentParser(
        description="Export Markdown, searchable PDF and reflowable EPUB"
    )
    parser.add_argument(
        "source",
        type=Path,
        nargs="?",
        help="PDF to convert, or book name/folder to proofread. Omit to discover books.",
    )
    parser.add_argument("--list", action="store_true", help="List available books (alias: list)")
    parser.add_argument("-o", "--output", type=Path, help="Output directory (default: beside PDF)")
    parser.add_argument("-l", "--language", default="ben", help="Tesseract language (default ben)")
    parser.add_argument(
        "-j", "--workers", type=int, default=4, help="OCR processes, 1–32 (default: 4)"
    )
    parser.add_argument("--config", type=Path, help="JSON book settings")
    parser.add_argument("--cache", type=Path, help="Page cache (default: OUTPUT/.scanbook)")
    parser.add_argument("--tessdata", type=Path, help="Directory containing Tesseract traineddata")
    parser.add_argument(
        "--dpi", type=int, default=200, help="Rendering resolution, 72–600 (default: 200)"
    )
    parser.add_argument(
        "--ocr",
        choices=["auto", "always", "never"],
        default="auto",
        help="Select pages to recognize (default: auto)",
    )
    parser.add_argument(
        "--review", action="store_true", help="Write a TSV of uncertain and changed OCR words"
    )
    parser.add_argument("--force", action="store_true", help="Replace existing exports")
    parser.add_argument(
        "--proofread", action="store_true", help="Start the local scan review interface"
    )
    parser.add_argument("--dictionary", type=Path, help="Extra UTF-8 word list for --proofread")
    parser.add_argument(
        "--log", type=Path, help="Activity log (default: ~/.cache/scanbook/scanbook.log)"
    )
    parser.add_argument("--no-progress", action="store_true", help="Hide terminal progress")
    args = parser.parse_args()
    path = vars(args).pop("log")
    progress = not vars(args).pop("no_progress")
    try:
        with session(path, progress=progress):
            run(args)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


def run(args):
    """Resolve paths and pass only conversion settings to the selected workflow."""
    proofread = vars(args).pop("proofread")
    dictionary = vars(args).pop("dictionary")
    listing = vars(args).pop("list")
    if args.source == Path("list") and not listing:
        listing = True
        args.source = None
    if (
        listing
        or not args.source
        or args.source.is_dir()
        or (not args.source.exists() and args.source.suffix.lower() != ".pdf")
    ):
        args.source = choose_book(args.source, listing)
        if listing:
            return
        proofread = True
    if proofread:
        review_defaults(args)
    log.info("Options: %s proofread=%s dictionary=%s", args, proofread, dictionary)
    if args.config:
        args.config = json.loads(args.config.read_text(encoding="utf8"))
    if proofread:
        from scanbook_ocr.web import serve

        serve(vars(args), dictionary)
        return
    if dictionary:
        raise ValueError("--dictionary requires --proofread")
    for path in convert(**vars(args)):
        print(path)


if __name__ == "__main__":
    main()
