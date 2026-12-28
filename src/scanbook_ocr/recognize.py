"""Manage language data, page rendering and parallel OCR with a resumable cache."""

import hashlib
import os
import re
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from multiprocessing import get_context
from pathlib import Path
from urllib.request import urlopen

import pymupdf as pdf
import tesserocr

from .activity import log, track

MODELS = {
    "ben": ("best", "1cd0129288d1f74f6661c35e638e487bd146a66bb732ecd9e011e48dcb0df623"),
    "eng": ("fast", "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
}


def digest(path):
    """Hash a source or model file without loading it all into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def model_dir():
    """Locate the configured or default Tesseract data directory."""
    return Path(os.environ.get("TESSDATA_PREFIX") or Path.home() / ".cache/scanbook/tessdata")


def models(language, directory):
    """Install missing official models and return their cache fingerprints."""
    hashes = []
    for code in language.split("+"):
        if not re.fullmatch("[a-zA-Z0-9_]+", code):
            raise ValueError(f"Invalid language: {code}")
        target = directory / f"{code}.traineddata"
        if not target.exists():
            log.info("Preparing missing language model %s", target)
            if code not in MODELS:
                raise ValueError(f"Install {target} or supply --tessdata")
            variant, expected = MODELS[code]
            directory.mkdir(parents=True, exist_ok=True)
            url = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_{variant}/main/{target.name}"
            with urlopen(url, timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"Checksum mismatch: {target.name}")
            atomic(target, data)
        log.info("Using language model %s", target)
        hashes.append(digest(target))
    return hashes


def atomic(target, data):
    """Publish a complete file by replacing its destination on the same filesystem."""
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.close()
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)


def init_worker(source, cache, language, directory, dpi):
    """Open one PDF and one reusable Tesseract engine per worker."""
    global doc, engine, folder, resolution
    os.environ["OMP_THREAD_LIMIT"] = "1"
    doc = pdf.open(source)
    engine = tesserocr.PyTessBaseAPI(path=str(directory), lang=language, psm=tesserocr.PSM.AUTO)
    folder, resolution = cache, dpi


def image(page, dpi):
    """Use an aligned upright scan directly, otherwise render a bounded grayscale page."""
    images = page.get_images()
    if len(images) == 1 and not page.rotation and not images[0][1]:
        xref = images[0][0]
        locations = page.get_image_rects(xref, transform=True)
        if len(locations) == 1:
            rect, m = locations[0]
            if (
                max(map(abs, rect - page.rect)) < 0.1
                and m.a > 0
                and m.d > 0
                and not m.b
                and not m.c
                and images[0][2] * images[0][3] <= 32_000_000
            ):
                return pdf.Pixmap(page.parent, xref).pil_image().convert("L")
    scale = min(dpi / 72, (32_000_000 / page.rect.get_area()) ** 0.5)
    return page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY).pil_image()


def recognize(number):
    """Recognize and cache a single one-based PDF page in a worker process."""
    try:
        engine.SetImage(image(doc[number - 1], resolution))
        engine.SetSourceResolution(resolution)
        data = engine.GetTSVText(0)
        if not data.startswith("1\t"):
            raise ValueError("Invalid OCR output")
        atomic(folder / f"{number}.tsv", data.encode())
        return number
    except Exception as exc:
        raise RuntimeError(f"OCR failed on PDF page {number}: {exc}") from exc


def cache_folder(source, language, directory, dpi, cache):
    """Identify the page cache for exactly this PDF, model and rendering setup."""
    signature = (
        1,
        digest(source),
        language,
        models(language, directory),
        dpi,
        tesserocr.__version__,
    )
    return cache / hashlib.sha256(repr(signature).encode()).hexdigest()


def scan(source, numbers, *, language, directory, dpi, workers, cache, progress=None):
    """Reuse valid cached pages and report uncached pages as workers finish them."""
    folder = cache_folder(source, language, directory, dpi, cache)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    pending = [n for n in numbers if not (folder / f"{n}.tsv").is_file()]
    log.info("OCR cache %s: %d hits, %d pending", folder, len(numbers) - len(pending), len(pending))
    if pending:
        with ProcessPoolExecutor(
            max_workers=min(workers, len(pending)),
            mp_context=get_context("spawn"),
            initializer=init_worker,
            initargs=(source, folder, language, directory, dpi),
        ) as pool:
            jobs = {pool.submit(recognize, n): n for n in pending}
            for done, job in enumerate(track(as_completed(jobs), "Recognizing text", len(jobs)), 1):
                if job.exception():
                    log.error("OCR failed on page %d", jobs[job])
                log.debug("OCR complete: page %d", job.result())
                if progress:
                    progress(done, len(pending))
    return folder
