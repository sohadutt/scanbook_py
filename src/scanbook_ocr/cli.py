"""Discover books and launch conversion or local review."""

import argparse
import json
import sys
from pathlib import Path

from scanbook_ocr import __version__, convert
from scanbook_ocr.activity import log, session
from scanbook_ocr.settings import ensure_config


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


def library_root(source=None):
    """Use a supplied directory or the local books folder."""
    if source and source.is_dir():
        return source
    if Path("books").is_dir() or Path("src/scanbook_ocr").is_dir():
        return Path("books")
    return Path(".")


def choose_book(source, listing):
    """Resolve a title or the number displayed by the list command."""
    root = library_root(source)
    books = discover(root) if root.exists() else []
    log.info("Discovered %d source PDFs under %s", len(books), root.resolve())
    if source and not source.is_dir():
        name = str(source).casefold()
        if not listing and name.isdecimal() and 1 <= int(name) <= len(books):
            return books[int(name) - 1]
        books = [
            p
            for p in books
            if name in (p.stem.casefold(), p.name.casefold(), p.parent.name.casefold())
        ]
    if not books:
        if listing:
            print(f"No books yet. Add PDFs to {root.resolve()}.")
            return None
        raise ValueError(f"No matching book in {root.resolve()}. Add a PDF or pass its path.")
    if len(books) == 1 and not listing:
        return books[0]
    for i, path in enumerate(books, 1):
        print(f"{i}. {path}", file=sys.stdout if listing else sys.stderr)
    if listing:
        return None
    raise ValueError("Several books match. Select a number with scanbook review NUMBER.")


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


def main():
    """Parse command-line options and report errors without hiding the log location."""
    parser = argparse.ArgumentParser(
        prog="scanbook",
        description="Open the local book library, proofread scans or export a PDF.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  scanbook                   Open the library in your browser
  scanbook list              Show book numbers and paths
  scanbook config            Create missing JSON files for all books
  scanbook config 2          Create settings for book 2
  scanbook review 1          Open the first book for proofreading
  scanbook review night      Open a book by name
  scanbook convert book.pdf  Export EPUB, Markdown and searchable PDF""",
    )
    parser.add_argument(
        "source",
        type=Path,
        nargs="?",
        help="PDF to convert, book name or number to proofread, or library folder.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"Scanbook {__version__}")
    parser.add_argument("--list", action="store_true", help="List available books (alias: list)")
    parser.add_argument(
        "--no-browser", action="store_true", help="Print the local URL without launching a browser"
    )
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
        "--proofread", action="store_true", help="Open a PDF in the review interface"
    )
    parser.add_argument("--dictionary", type=Path, help="Extra UTF-8 word list for --proofread")
    parser.add_argument(
        "--log", type=Path, help="Activity log (default: ~/.cache/scanbook/scanbook.log)"
    )
    parser.add_argument("--no-progress", action="store_true", help="Hide terminal progress")
    argv = sys.argv[1:]
    command = (
        argv.pop(0)
        if argv and argv[0] in {"list", "review", "convert", "library", "config"}
        else None
    )
    args = parser.parse_args(argv)
    if command == "convert" and (not args.source or args.source.suffix.lower() != ".pdf"):
        parser.error("Use scanbook convert PATH.pdf")
    args.list |= command == "list"
    args.proofread |= command in {"review", "library"}
    path = vars(args).pop("log")
    progress = not vars(args).pop("no_progress")
    try:
        with session(path, progress=progress):
            if command == "config":
                configure(args)
            else:
                run(args)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


def configure(args):
    """Create settings for one named book, one directory or the full library."""
    if not args.source or args.source.is_dir():
        root = library_root(args.source)
        sources = discover(root) if root.exists() else []
    else:
        sources = [args.source if args.source.is_file() else choose_book(args.source, False)]
    if not sources:
        raise ValueError("No source PDFs found")
    for source in sources:
        options = argparse.Namespace(**vars(args))
        options.source = source
        review_defaults(options)
        path = source.with_suffix(".json")
        exists = path.exists()
        config = ensure_config(source, vars(options))
        print(
            f"{'Kept' if exists else 'Created'} {path} · {len(config.get('chapters', []))} chapters"
        )


def run(args):
    """Resolve paths and pass only conversion settings to the selected workflow."""
    proofread = vars(args).pop("proofread")
    dictionary = vars(args).pop("dictionary")
    listing = vars(args).pop("list")
    no_browser = vars(args).pop("no_browser")
    if listing:
        choose_book(args.source, True)
        return
    root = library_root(args.source)
    if not args.source or args.source.is_dir():
        args.source = None
        proofread = True
    elif not args.source.exists() and args.source.suffix.lower() != ".pdf":
        args.source = choose_book(args.source, listing)
        proofread = True
    log.info("Options: %s proofread=%s dictionary=%s", args, proofread, dictionary)
    if proofread:
        from scanbook_ocr.web import serve

        root.mkdir(exist_ok=True)
        if not args.source and (args.config or args.output or args.cache or args.force):
            args.source = choose_book(root, False)
        if args.source:
            review_defaults(args)
            if args.config:
                args.config = json.loads(args.config.read_text(encoding="utf8"))
        serve(vars(args), dictionary, root=root, browser=not no_browser)
        return
    if args.config:
        args.config = json.loads(args.config.read_text(encoding="utf8"))
    else:
        options = vars(args).copy()
        options["cache"] = args.cache or (args.output or args.source.parent) / ".scanbook"
        args.config = ensure_config(args.source, options)
    if dictionary:
        raise ValueError("--dictionary requires --proofread")
    for path in convert(**vars(args)):
        print(path)


if __name__ == "__main__":
    main()
