# Scanbook OCR

Turn a scanned or text-based PDF into an **EPUB for reading**, **Markdown for
editing**, and a **searchable PDF for checking the original layout**. One OCR
pass feeds all three files. Recognition runs locally, with Bengali as the default.

This repository is `epub_maker`. The command is `scanbook`, the Python distribution
is `scanbook-ocr`, and the import is `scanbook_ocr`.

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then choose
one installation method. Python 3.12 is the tested version. The package requires
Python 3.11 or later.

**Install the command** to use it from any directory:

```sh
uv tool install --python 3.12 git+https://github.com/sohadutt/epub_maker.git
scanbook --help
scanbook "My Book.pdf" -o editions
```

If your shell cannot find `scanbook`, run `uv tool update-shell` and open a new
terminal. To update a Git installation, repeat the install with `--reinstall`.

**Work from source** to use the lockfile, edit the code, or run tests:

```sh
git clone https://github.com/sohadutt/epub_maker.git
cd epub_maker
uv sync --locked --python 3.12
uv run scanbook --help
```

Use `uv run scanbook` in place of `scanbook` throughout this guide when working
from a checkout. If your platform lacks a `tesserocr` wheel, install Tesseract,
Leptonica development headers and `pkg-config` before installing the package.
On macOS these are available via `brew install tesseract leptonica pkg-config`.

## Keep one folder per book

The repository ignores `/books/`. Put private PDFs, settings and exports there.
For example, create a book folder and place `night.pdf` inside it:

```sh
mkdir -p books/night
cp "/path/to/your/book.pdf" books/night/night.pdf
uv run scanbook books/night/night.pdf -l eng -o books/night/output
```

```text
books/night/
├── night.pdf                  original input, never rewritten
├── night.json                 optional settings you supply
└── output/
    ├── night.epub             reflowable EPUB 3 with navigation and NCX
    ├── night.md               UTF-8 paragraphs, page markers and chapter links
    ├── night_searchable.pdf   original pages with an invisible OCR text layer
    └── .scanbook/             cached word positions and text, when OCR runs
```

Keep the Markdown and searchable PDF together so illustration links work.
The EPUB embeds its own images and fonts. Send just the `.epub` to your reader.

### Add chapter titles, authors, and artwork

Copy [examples/book.json](examples/book.json) and edit it to match your PDF.
The example needs at least seven pages. Settings are only read when you pass
`--config`. The second run below replaces all three exports; save any manual
edits elsewhere first.

```sh
cp examples/book.json books/night/night.json
# Edit books/night/night.json before running this command.
uv run scanbook books/night/night.pdf -l eng \
  --config books/night/night.json -o books/night/output --force
```

All page references are **one-based positions in the PDF viewer**. Count the
cover and preliminary pages. A two-page spread stored as one PDF page counts
once. Printed page numbers may differ.

| JSON key | Meaning |
| --- | --- |
| `title` | Book title. Falls back to PDF metadata, then the filename stem. |
| `locale` | EPUB language tag. Defaults to `bn` for `ben`, `en` for `eng`, otherwise `und`, using the first OCR language. `bn` embeds Noto Serif Bengali. |
| `cover` | Crop of PDF page 1: `[left, top, right, bottom]` as fractions from the upper-left corner. `[0, 0, 1, 1]` uses the whole page. Omit for no separate cover. |
| `start` | First page in the EPUB body. Set to `2` if the first page is solely a cover. Markdown still includes earlier pages. |
| `contents` | List of printed index pages to omit from EPUB and Markdown. They remain in the PDF. |
| `illustrations` | Pages to skip during OCR, embed as grayscale JPEGs in EPUB, and link from Markdown. Use for full-page art; any text on those pages remains part of the image. |
| `chapters` | Array of chapter records. A nonempty list replaces the PDF outline. Omit to use existing PDF bookmarks for navigation. |

Each chapter needs a unique integer `page` and a nonempty `title`. Optional
`author` adds a byline, and `printed` labels the Markdown contents link.
For example:

```json
{
  "title": "গল্পসংকলন",
  "locale": "bn",
  "chapters": [
    {"page": 1, "title": "ভূমিকা"},
    {"page": 3, "title": "নদীর ধারে", "author": "অরুণ সেন", "printed": "১"}
  ]
}
```

Use `"centered": true` on a chapter **only** when a scan has a centered title
and byline about 15% and 21.5% down the opening page. This option replaces
central OCR in the top quarter with the supplied text. Check the opening page
for lost body text if the layout differs.

Without chapters or bookmarks the EPUB groups pages in blocks of 25. The tool
does not infer a verified index from a printed contents page. Review headings,
authors and page positions before sharing an edition.

## Command reference

```text
scanbook SOURCE [-o DIR] [-l LANGUAGE] [-j WORKERS] [--config FILE]
         [--ocr auto|always|never] [--dpi DPI] [--cache DIR]
         [--tessdata DIR] [--force]
```

| Argument | Default | Use |
| --- | --- | --- |
| `SOURCE` | required | Nonempty, unlocked PDF. Quote paths with spaces. |
| `-o`, `--output` | source directory | Create this directory and write all three exports there. |
| `-l`, `--language` | `ben` | Tesseract code, e.g. `eng` or `ben+eng`. |
| `-j`, `--workers` | `4` | Number of OCR processes, from 1 to 32. |
| `--config` | none | UTF-8 JSON file as described above. |
| `--ocr` | `auto` | Select which pages need OCR. |
| `--dpi` | `200` | Rendering resolution, from 72 to 600. |
| `--cache` | `OUTPUT/.scanbook` | Directory for reusable per-page TSV data. |
| `--tessdata` | see below | Directory containing `.traineddata` files. |
| `--force` | off | Allow replacing existing exports, including manual edits. |

The CLI prints the three output paths to standard output. OCR progress goes to
standard error every ten uncached pages and at completion. A cached run can
finish without printing progress.

### Choosing an OCR mode

- `auto` recognizes pages that have PDF images and fewer than 100 alphabetic
  characters in the existing text. This catches many scans with text watermarks.
  Other pages use PyMuPDF's native text extraction.
- `always` runs OCR even when the PDF has a substantial text layer. Try it for
  garbled extraction. Existing text remains in the PDF, so selection may duplicate it.
- `never` reads existing text only. Pages with no usable body are represented
  as images in the EPUB and links in Markdown.

```sh
scanbook bilingual.pdf -l ben+eng --ocr always -j 2 -o editions
scanbook digital.pdf -l eng --ocr never -o editions
```

An upright full-page scan is read at its original pixel size when possible.
Other pages are rendered at the requested DPI with a 32-megapixel cap.
Raising DPI cannot recover detail missing from the original scan.

### Language data and offline use

Models are located in `--tessdata`, then `TESSDATA_PREFIX`, then
`~/.cache/scanbook/tessdata` in order of precedence. The first OCR run downloads
missing Bengali (`tessdata_best`) and English (`tessdata_fast`) models from
the official Tesseract repositories and verifies their SHA-256 checksums.
Existing local models are used as supplied.

For offline use, install the Python dependencies first and put every required
model in one directory. For example, this command expects `ben.traineddata`
and `eng.traineddata` in `~/models`:

```sh
scanbook bilingual.pdf -l ben+eng --tessdata "$HOME/models" -o editions
```

For another language, supply its traineddata file and set the matching `locale`
in the book JSON. The bundled font covers Bengali. Other scripts depend on
the reading device's fonts.

## Python library

From your own project, run `uv add git+https://github.com/sohadutt/epub_maker.git`.
The following script uses the same settings and output paths as the CLI:

```python
import json
from pathlib import Path

from scanbook_ocr import convert


if __name__ == "__main__":
    folder = Path("books/night")
    settings = json.loads((folder / "night.json").read_text(encoding="utf-8"))
    markdown, searchable_pdf, epub = convert(
        folder / "night.pdf",
        output=folder / "output",
        config=settings,
        language="eng",
        workers=4,
        progress=lambda done, total: print(f"{done}/{total}"),
    )
    print(epub)
```

Keep the main guard: worker processes import the calling module. `convert`
accepts paths as strings or `Path` objects and returns three absolute `Path`
objects. `config` takes a dictionary. Keyword arguments `ocr`, `dpi`, `cache`,
`tessdata`, and `force` follow the CLI defaults. `progress` receives completed
and total **uncached** OCR page counts. Handle `FileExistsError` for existing
outputs and `ValueError` for invalid settings.

## Reading and checking the result

1. Compare the opening, middle, and final pages with the PDF, especially dialogue,
   multi-column pages and faint print. Check a few title searches and bookmarks.
2. Open the EPUB and follow chapter links. Only the PDF retains the complete
   printed layout and inline artwork. Edits to Markdown do not update the EPUB.
3. Optionally run `epubcheck books/night/output/night.epub` with
   [EPUBCheck](https://www.w3.org/publishing/epubcheck/). Validation checks
   file structure; it cannot verify OCR spelling or device rendering.
4. For a Kindle, upload the EPUB through [Send to Kindle](https://www.amazon.com/sendtokindle)
   and sync over Wi-Fi. Amazon converts the book for your device. Older Kindles
   generally cannot open EPUB files copied directly by USB. Check Bengali
   conjuncts and font selection after conversion.

## Recovery, privacy, and cleanup

Workers reuse a Tesseract engine and save each completed page separately.
Restart an interrupted conversion with the same command. Cache identity includes
the source PDF contents, OCR languages, model file contents, DPI and `tesserocr`
version. Changing a chapter title or worker count can reuse the same cache.
`--force` replaces exports; it does **not** invalidate OCR.

| Symptom | What to check |
| --- | --- |
| Only a watermark appears | Try `--ocr always` and check that the correct languages are selected. |
| OCR is slow or memory is low | Reduce `-j` to `1` or `2`. Keep the same cache directory when resuming. |
| Missing model or checksum mismatch | Check the model folder, filenames and network. Supply a trusted copy via `--tessdata`. |
| Invalid cached TSV | Move the affected page's TSV out of the cache and rerun. For a clean pass, use a new `--cache` directory. |
| Duplicate cover or printed contents | Adjust `start` and `contents` using PDF positions. |
| Output already exists | Choose a new `-o` folder or back up edits before passing `--force`. |

PDFs are processed locally. Uploading an EPUB to Amazon is a separate, optional
step. The cache contains readable text. Keep private data under `books/`;
Git ignores this folder and release packages exclude it. Check `git status`
before publishing, particularly if you export elsewhere. Back up the PDF,
JSON and any corrected editions. To reclaim space, delete only that book's
`output/.scanbook/` directory when you no longer need to resume OCR.

## Development

```sh
uv sync --locked --python 3.12
uv run ruff check
uv run ruff format --check src tests
uv run pytest -q
SCANBOOK_RUN_OCR=1 uv run pytest -q
uv build
```

The default tests generate small PDFs locally. The optional OCR test requires
English traineddata and checks search, page appearance and cache reuse. The CI
workflow runs the OCR test as well. Build artifacts go to `dist/`.

| Path | Responsibility |
| --- | --- |
| `src/scanbook_ocr/cli.py` | Argument parsing, progress and errors |
| `src/scanbook_ocr/convert.py` | Settings, page selection and export orchestration |
| `src/scanbook_ocr/recognize.py` | Model downloads, worker pool, rendering and cache |
| `src/scanbook_ocr/layout.py` | TSV parsing, paragraph grouping and PDF text placement |
| `src/scanbook_ocr/reader.py` | EPUB packaging, images, typography and navigation |
| `tests/` | Generated fixtures and conversion checks |

## License

The code is licensed under [GNU AGPL version 3](LICENSE). The bundled
[Noto Serif Bengali](https://github.com/notofonts/noto-fonts) font is distributed
under the [SIL Open Font License](src/scanbook_ocr/OFL.txt). Use books you
have permission to process and share.
