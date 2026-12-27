import argparse
import json
import sys
from pathlib import Path

from . import convert


def report(done, total):
    if done % 10 == 0 or done == total:
        print(f"OCR {done}/{total}", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(
        description="Export Markdown, searchable PDF and reflowable EPUB"
    )
    parser.add_argument("source", type=Path, help="Unlocked PDF to convert")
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
    parser.add_argument("--force", action="store_true", help="Replace existing exports")
    args = parser.parse_args()
    try:
        if args.config:
            args.config = json.loads(args.config.read_text(encoding="utf8"))
        for path in convert(**vars(args), progress=report):
            print(path)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
