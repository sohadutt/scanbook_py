import hashlib
import os
import re
import tempfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from urllib.request import urlopen

import pymupdf as pdf
import tesserocr

MODELS = {
    "ben": ("best", "1cd0129288d1f74f6661c35e638e487bd146a66bb732ecd9e011e48dcb0df623"),
    "eng": ("fast", "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def model_dir():
    return Path(os.environ.get("TESSDATA_PREFIX") or Path.home() / ".cache/scanbook/tessdata")


def models(language, directory):
    hashes = []
    for code in language.split("+"):
        if not re.fullmatch("[a-zA-Z0-9_]+", code):
            raise ValueError(f"Invalid language: {code}")
        target = directory / f"{code}.traineddata"
        if not target.exists():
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
        hashes.append(digest(target))
    return hashes


def atomic(target, data):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.close()
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)


def init_worker(source, cache, language, directory, dpi):
    global doc, engine, folder, resolution
    os.environ["OMP_THREAD_LIMIT"] = "1"
    doc = pdf.open(source)
    engine = tesserocr.PyTessBaseAPI(path=str(directory), lang=language, psm=tesserocr.PSM.AUTO)
    folder, resolution = cache, dpi


def image(page, dpi):
    # Use the original scan only when it aligns with the complete, upright page.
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


def scan(source, numbers, *, language, directory, dpi, workers, cache, progress=None):
    signature = (
        1,
        digest(source),
        language,
        models(language, directory),
        dpi,
        tesserocr.__version__,
    )
    folder = cache / hashlib.sha256(repr(signature).encode()).hexdigest()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    pending = [n for n in numbers if not (folder / f"{n}.tsv").is_file()]
    if pending:
        with ProcessPoolExecutor(
            max_workers=min(workers, len(pending)),
            mp_context=get_context("spawn"),
            initializer=init_worker,
            initargs=(source, folder, language, directory, dpi),
        ) as pool:
            for done, _ in enumerate(pool.map(recognize, pending), 1):
                if progress:
                    progress(done, len(pending))
    return folder
