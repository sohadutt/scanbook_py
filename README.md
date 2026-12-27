# Scanbook OCR

Convert a scanned book into a reflowable EPUB, a searchable copy of the original PDF,
and UTF-8 Markdown. The default language is Bengali. Recognition runs locally.

## CLI

Install [uv](https://docs.astral.sh/uv/) and run:

```sh
uv tool install --python 3.12 git+https://github.com/sohadutt/epub_maker.git
scanbook book.pdf -o editions
```

For a checkout, use `uv run --python 3.12 scanbook book.pdf -o editions`.
On platforms without a `tesserocr` wheel, install Tesseract and Leptonica development
headers before building. The first scan downloads checksum-verified Bengali (`best`)
or English (`fast`) Tesseract models into `~/.cache/scanbook/tessdata`.
For offline use, provide models with `--tessdata DIR` or `TESSDATA_PREFIX`.

```sh
scanbook novel.pdf --language eng --workers 2
scanbook anthology.pdf --language ben+eng --config book.json -o editions --force
scanbook document.pdf --ocr never
```

Outputs are `book.md`, `book_searchable.pdf`, and `book.epub`. Existing outputs
require `--force`. Send the EPUB through [Send to Kindle](https://www.amazon.com/sendtokindle);
Amazon converts it for the device. Font support varies by firmware.

### Book settings

The optional JSON file lets you supply a reviewed index when the scan has no PDF bookmarks.
Use **one-based PDF page positions**, including covers and spreads.

```json
{
  "title": "Night Stories",
  "locale": "en",
  "cover": [0, 0, 1, 1],
  "start": 3,
  "contents": [2],
  "illustrations": [5],
  "chapters": [
    {"page": 3, "title": "The Lantern", "author": "A. Roy", "printed": "1"},
    {"page": 7, "title": "The River", "author": "R. Sen", "printed": "6"}
  ]
}
```

- `cover` crops page 1 for the EPUB using fractions `[left, top, right, bottom]`.
  `start` sets the first EPUB body page.
- `contents` omits printed index pages from the reflowed text. `illustrations`
  preserves full-page artwork as JPEGs in the EPUB and links in Markdown.
- `chapters` replaces the PDF outline. When omitted, existing bookmarks supply headings.
  Without bookmarks the EPUB uses groups of 25 pages. `printed` labels Markdown links.
- Set `"centered": true` **on a chapter** only for layouts with its centered title and
  byline around 15% and 21.5% down the page. This replaces central OCR in the top quarter.
- `locale` is the EPUB language tag. `bn` embeds Noto Serif Bengali.

## Python

```python
from scanbook_ocr import convert

if __name__ == "__main__":
    markdown, searchable_pdf, epub = convert(
        "book.pdf", output="editions", language="ben", workers=4,
        config={"title": "My collection", "start": 2},
    )
```

Use the main guard for multiprocessing. `convert` returns three `pathlib.Path` objects.
Pass `progress=callback` for `(completed, total)` counts of uncached OCR pages.

## Accuracy, performance, and privacy

`--ocr auto` recognizes pages containing images and fewer than 100 alphabetic
characters. Other pages use native PDF text. Use `--ocr always` for broken text layers
or `--ocr never` to disable recognition. An upright full-page scan is read directly;
other layouts are rendered at `--dpi` (200 by default, capped at 32 megapixels).
OCR can misread faint text, columns, punctuation, or illustrations. Review the extracted
text against the original. Only the PDF preserves every page layout and inline image.

Workers reuse a Tesseract engine. Each recognized page is saved once for all three
outputs. Rerunning with the same PDF, models, DPI and cache reuses completed pages.
The output directory's `.scanbook/` folder contains **readable private text**;
use `--cache DIR` to relocate it or delete it after conversion. Keep source books,
exports, and settings out of public repositories.

## Development

```sh
uv sync --locked --python 3.12
uv run ruff check
SCANBOOK_RUN_OCR=1 uv run pytest -q
uv build --wheel
epubcheck editions/book.epub
```

Code: GNU AGPL version 3. The bundled [Noto Serif Bengali](https://github.com/notofonts/noto-fonts)
font is distributed under the [SIL Open Font License](src/scanbook_ocr/OFL.txt).
