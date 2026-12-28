# Scanbook OCR

Turn a scanned or text-based PDF into an **EPUB for reading**, **Markdown for
editing**, and a **searchable PDF for checking the original layout**. One OCR
pass feeds all three files. Recognition runs locally, with Bengali as the default.

This repository is `epub_maker`. The command is `scanbook`, the Python distribution
is `scanbook-ocr`, and the import is `scanbook_ocr`.

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then choose
one installation method. Scanbook requires Python 3.15 or later. The checkout
pins Python 3.15 in `.python-version`, so `uv` selects it automatically.
The project uses PyMuPDF 1.x to avoid the Python 3.15 wheel dependency on
ONNX Runtime introduced by the PyMuPDF 2.x bundle.

**Install the command** to use it from any directory:

```sh
uv tool install --python 3.15 git+https://github.com/sohadutt/epub_maker.git
scanbook --help
scanbook "My Book.pdf" -o editions
```

If your shell cannot find `scanbook`, run `uv tool update-shell` and open a new
terminal. To update a Git installation, repeat the install with `--reinstall`.

**Work from source** to use the lockfile, edit the code, or run tests:

```sh
git clone https://github.com/sohadutt/epub_maker.git
cd epub_maker
uv sync --locked
uv run scanbook --help
```

Use `uv run scanbook` in place of `scanbook` throughout this guide when working
from a checkout. If your platform lacks a `tesserocr` wheel, install Tesseract,
Leptonica development headers and `pkg-config` before installing the package.
On macOS these are available via `brew install tesseract leptonica pkg-config`.

### Version and updates

Click the version beside **Scanbook** in the library or proofreading screen to
see the running version and **Check for updates**. The app checks GitHub once
per web session in the background. It sends no book data. Offline, the running
version remains visible. You can also run `scanbook --version`.

Scanbook compares stable GitHub releases tagged `X.Y` or `X.Y.Z` (with an
optional `v` prefix) with the
installed package. Until the first release, it uses the version in `main` on
[GitHub](https://github.com/sohadutt/scanbook_py). A version bump is needed
for a new update to appear. Before publishing a release, bump `version` in
`pyproject.toml`, run `uv sync`, and commit both `pyproject.toml` and `uv.lock`.
Tag that commit with the matching version (for example, `v0.2.0` for `0.2.0`).
Scanbook blocks installation if the tag and package version disagree.

When **Update** appears, save your work in all tabs, review the linked changes
and confirm installation. The updater supports `uv tool` installs and clean
`main` checkouts that can fast-forward. Other installations need their original
package manager. After installation, stop the server with Ctrl+C and restart it
using the command shown in the dialog.

### Open your books

From the project directory, run:

```sh
uv run scanbook
```

The browser opens a searchable library of PDFs in `books/` and its immediate
subfolders. **Add PDF** copies a local PDF (up to 1 GB) into a new book folder.
Select a title to preview the cover, see its page count, and download available
editions. **Start proofreading** prepares the selected book and shows progress.
Use **Refresh** after adding PDFs outside the app.

During proofreading, switch titles with the book menu or return to **Library**.
Save pending approvals before switching. Each server supports one active review;
opening another book invalidates older review tabs to prevent misplaced edits.
Use the terminal shortcuts to go straight to a book or convert a PDF:

```sh
uv run scanbook list
uv run scanbook review 1
uv run scanbook review night
uv run scanbook library /path/to/books
uv run scanbook convert books/night/night.pdf -l eng -o books/night/output
```

`scanbook night` remains a shortcut for `scanbook review night`. Numbers follow
the current `list` order. Files ending in `_searchable.pdf` are excluded from
discovery. Use `--no-browser` to print the local URL without launching a browser.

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
├── night.json                 automatically generated book settings
└── output/
    ├── night.epub             reflowable EPUB 3 with navigation and NCX
    ├── night.md               UTF-8 paragraphs, page markers and chapter links
    ├── night_searchable.pdf   original pages with an invisible OCR text layer
    └── .scanbook/             cached word positions and text, when OCR runs
```

Keep the Markdown and searchable PDF together so illustration links work.
The EPUB embeds its own images and fonts. Send just the `.epub` to your reader.

### Add chapter titles, authors, and artwork

Scanbook creates a matching UTF-8 JSON file beside the PDF on import, first
review or CLI conversion. Existing settings are reused. To prepare settings
without converting, use one of these commands:

```sh
uv run scanbook config          # Generate missing settings across the library
uv run scanbook config 2        # Use the number from scanbook list
uv run scanbook config night -l eng
```

In the library, select a book and click **Create settings** or **Book settings**.
Edit the title, EPUB language, cover, page ranges and chapters. **Find missing
chapters** suggests PDF bookmarks and repeated title/byline layouts from an
existing matching OCR cache. For a new scan, run proofreading first to populate
the cache. Check the suggestions before saving. OCR can misread names and miss
stories. **Edit JSON** also exposes correction rules and **Download JSON** saves
a portable copy of your draft.

**Save settings** updates the JSON only. **Save & rebuild** replaces the existing
exports using the new settings and saved approvals. Back up manual export edits
before rebuilding. Use `--config FILE` for a separate configuration instead of
the adjacent file. See [examples/book.json](examples/book.json) for a sample.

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
| `corrections` | OCR word replacements for the whole book or individual PDF pages. See below. |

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

Use `"centered": true` only for a centered title and byline. Scanbook first
checks for two short centered opening lines. Otherwise it uses positions about
15% and 21.5% down the page and removes remaining central OCR in the top
quarter. Check the opening page for lost body text if the layout differs.

Without chapters or bookmarks the EPUB groups pages in blocks of 25. The tool
does not infer a verified index from a printed contents page. Review headings,
authors and page positions before sharing an edition.

## Command reference

```text
scanbook [library|list|config|review|convert] [SOURCE] [--list] [--no-browser]
         [-o DIR] [-l LANGUAGE] [-j WORKERS] [--config FILE]
         [--ocr auto|always|never] [--dpi DPI] [--cache DIR]
         [--tessdata DIR] [--review] [--proofread] [--dictionary FILE] [--force]
         [--log FILE] [--no-progress]
```

| Argument | Default | Use |
| --- | --- | --- |
| `SOURCE` | discover books | Book name or number for proofreading, library folder, or unlocked PDF for conversion. Quote paths with spaces. |
| `--no-browser` | off | Print the local web address without opening a browser. |
| `--list` | off | List discovered PDFs and exit. Also available as `scanbook list`. |
| `-o`, `--output` | source directory | Create this directory and write all three exports there. |
| `-l`, `--language` | `ben` | Tesseract code, e.g. `eng` or `ben+eng`. |
| `-j`, `--workers` | `4` | Number of OCR processes, from 1 to 32. |
| `--config` | matching JSON beside PDF | Use an explicit UTF-8 JSON configuration. |
| `--ocr` | `auto` | Select which pages need OCR. |
| `--dpi` | `200` | Rendering resolution, from 72 to 600. |
| `--cache` | `OUTPUT/.scanbook` | Directory for reusable per-page TSV data. |
| `--tessdata` | see below | Directory containing `.traineddata` files. |
| `--review` | off | Write `SOURCE_STEM.review.tsv` beside the three exports. |
| `--proofread` | off | Open a PDF directly for review, equivalent to `scanbook review FILE.pdf`. |
| `--dictionary` | none | Add a whitespace-separated UTF-8 word list to the proofreading vocabulary. |
| `--force` | off | Allow replacing existing exports, including manual edits. |
| `--log` | `~/.cache/scanbook/scanbook.log` | Specify a different activity log. |
| `--no-progress` | off | Hide terminal progress while keeping the activity log. |

### Progress and logs

The terminal shows progress for page checks, uncached OCR, page preparation,
EPUB sections, PDF text placement and background retries. Bars include counts,
elapsed time, processing rate and estimated time remaining. Redirected standard
error gets periodic summaries. Conversion paths go to standard output.

In the browser, **Reviewed** counts approved words and matched rules across
the entire book, including queued approvals. **OCR retries** tracks the
background queue including cached results. A completed retry still needs a
human decision. A separate indicator appears during **Save & rebuild**.

The server terminal shows incoming requests, operation names, HTTP status codes
and elapsed time, including time spent streaming responses. It also shows OCR,
exports, update checks and errors. Request logs omit session tokens, query strings
and request bodies. Keep the private startup link out of shared screenshots.

The activity log includes timestamps, process IDs, paths, settings, cache hits,
page processing, timings, retry counts, HTTP response codes, approvals, exports
and failures. It rotates at 5 MB and keeps three backups. It omits recognized
text, replacement values and private session URLs. Paths can reveal book names;
check logs before sharing them.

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

## Proofreading OCR

### Review scans in your browser

```sh
uv run scanbook
```

In an interactive terminal the browser opens automatically. Otherwise open
the printed `127.0.0.1` link on this computer. Stop with Ctrl+C and resume
with the same command. Opening an existing edition leaves its files alone.
**Save & rebuild** replaces exports, including any direct edits to them.

For `night.pdf`, proofreading picks up `night.json` and the existing OCR
cache, enables the review report, and finds saved edits in `proof/`,
`corrected/`, `output/` or beside the PDF. It reuses an existing `proof/`
or `corrected/` EPUB when there are no saved edits. New reviews use `proof/`
and `output/.scanbook/`. Explicit paths override these defaults. If multiple
editions have saved edits, choose one with `-o`. For nondefault OCR language,
DPI or models, pass the same options used for conversion.

1. Compare the orange outline in the scan with the highlighted OCR word.
   Search by word or PDF page. **Both retries agree on a change** shows
   suggestions supported by the vocabulary and both enhanced crops. Switch
   back to this filter to refresh it as background retries finish.
2. Select a suggestion or type the reading, including any punctuation.
   **Approve & next** queues only this occurrence. Use **Skip** when uncertain.
   To revise a queued approval, find it under **Reviewed**.
3. **Save & rebuild** writes `SOURCE_STEM.edits.json` and refreshes all three
   exports. Keep that file with the output directory. Subsequent conversions
   load it automatically. These edits take priority over book JSON rules and
   are tied to the original OCR cache identity. Choose a new output directory
   when changing the source PDF, model or DPI.

The interface retries flagged words locally with contrast adjustment, slight
rotation, noise filtering and a second black-and-white pass. It caches retry
results in `.scanbook`. A statistical language model counts high-confidence
words and adjacent word pairs in the book. It ranks similar spellings using
those counts and the retry results. Add author names or specialist vocabulary
with `--dictionary words.txt`. Suggestions require approval; agreement alone
cannot establish what was printed. The local server and cache contain book
text. Keep the link private.

### Export a report and correct recurring errors

Run with `--review` (Python: `review=True`) to list changed OCR words and
words with Tesseract confidence below 60. The tab-separated report includes
the PDF page, confidence, original word, output word and original line. Check
the scan before accepting a reading. High-confidence errors can still occur.

Bengali OCR automatically cleans a few recurring errors such as `অজন্র` →
`অজস্র`. Add verified fixes to the book JSON and rerun with the same cache:

```json
{
  "corrections": {
    "all": {"কিনু": "কিন্তু", "ভুত": "ভূত"},
    "12": {"কিনু": "কিনু", "ভুত!": "ভূত?"}
  }
}
```

Page rules take priority. Here page 12 preserves a character's name. Each
rule matches a single, case-sensitive OCR token, first literally and then
without surrounding punctuation. A bare word preserves surrounding punctuation.
An empty replacement removes the token. Replacements are applied once, so
they cannot trigger another rule. All three editions use the corrected OCR;
the source, cached TSV, native PDF text and configured headings stay unchanged.
Use `--force` only after backing up edits to previous exports.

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
uv sync --locked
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
| `src/scanbook_ocr/activity.py` | Rotating activity logs and terminal progress |
| `src/scanbook_ocr/convert.py` | Settings, page selection and export orchestration |
| `src/scanbook_ocr/recognize.py` | Model downloads, worker pool, rendering and cache |
| `src/scanbook_ocr/layout.py` | TSV parsing, paragraph grouping and PDF text placement |
| `src/scanbook_ocr/proofread.py` | OCR corrections and review rows |
| `src/scanbook_ocr/studio.py` | Word crops, OCR retries, vocabulary and saved approvals |
| `src/scanbook_ocr/library.py`, `library.html` | Book discovery, import, selection and downloads |
| `src/scanbook_ocr/settings.py` | Book JSON generation, chapter suggestions and validated saves |
| `src/scanbook_ocr/web.py`, `review.html` | Local server and proofreading interface |
| `src/scanbook_ocr/reader.py` | EPUB packaging, images, typography and navigation |
| `tests/` | Generated fixtures and conversion checks |

## License

The code is licensed under [GNU AGPL version 3](LICENSE). The bundled
[Noto Serif Bengali](https://github.com/notofonts/noto-fonts) font is distributed
under the [SIL Open Font License](src/scanbook_ocr/OFL.txt). Use books you
have permission to process and share.
