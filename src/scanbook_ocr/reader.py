"""Reflowable EPUB 3 with legacy NCX navigation."""

from html import escape
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from ebooklib import epub

from .activity import track
from .recognize import image


def jpeg(page, crop=None):
    """Encode an illustration or normalized cover crop for the EPUB."""
    if crop:
        im = page.get_pixmap(dpi=180).pil_image()
        im = im.crop(tuple(round(v * size) for v, size in zip(crop, im.size * 2)))
    else:
        im = image(page, 180)
    im.thumbnail((1200, 1600))
    output = BytesIO()
    im.save(output, "JPEG", quality=88, optimize=True)
    return output.getvalue()


def write_epub(path, doc, title, language, sections, cover):
    """Package chapters, artwork, fonts and navigation into an EPUB archive."""
    book = epub.EpubBook()
    book.set_identifier("urn:uuid:" + str(uuid4()))
    book.set_title(title)
    book.set_language(language)
    bengali = language == "bn"
    if cover:
        book.set_cover("cover.jpg", jpeg(doc[0], cover))
        book.get_item_with_id("cover").is_linear = True
    css = """
    body {line-height:1.55; margin: 0 4%;}
    h1 {font-size:1.45em; text-align:center; margin:1.7em 0 .6em;}
    h2 {font-size:1.1em; text-align:center; margin:0 0 1.8em;}
    p {margin:0; text-indent:1.2em;}
    h1+p, h2+p {text-indent:0;}
    img {width:100%; height:auto;}
    """
    if bengali:
        assets = Path(__file__).parent
        book.add_item(
            epub.EpubItem(
                uid="font",
                file_name="bengali.ttf",
                media_type="font/ttf",
                content=(assets / "bengali.ttf").read_bytes(),
            )
        )
        css = (
            """@font-face {font-family: Bengali; src:url('bengali.ttf');}
        body {font-family:Bengali,serif;}"""
            + css
        )
    style = epub.EpubItem(
        uid="style", file_name="book.css", media_type="text/css", content=css.encode()
    )
    book.add_item(style)
    chapters = []
    for i, (name, author, blocks) in enumerate(
        track(sections, "Building EPUB", len(sections), "section"), 1
    ):
        chapter = epub.EpubHtml(title=name, file_name=f"part{i}.xhtml", lang=language)
        body = [f"<h1>{escape(name)}</h1>"]
        if author:
            body.append(f"<h2>{escape(author)}</h2>")
        for block in blocks:
            if isinstance(block, int):
                file = f"illustration{block}.jpg"
                book.add_item(
                    epub.EpubItem(
                        uid=f"image{block}",
                        file_name=file,
                        media_type="image/jpeg",
                        content=jpeg(doc[block - 1]),
                    )
                )
                body.append(f'<div><img src="{file}" alt="Illustration {block}"/></div>')
            else:
                body.append(f"<p>{escape(block)}</p>")
        chapter.content = "".join(body)
        chapter.add_item(style)
        book.add_item(chapter)
        chapters.append(chapter)
    book.toc = chapters.copy()
    if bengali:
        license_page = epub.EpubHtml(title="Font license", file_name="license.xhtml", lang="en")
        license_page.content = "<h1>Noto Serif Bengali</h1>" + "".join(
            f"<p>{escape(p)}</p>" for p in (assets / "OFL.txt").read_text().split("\n\n")
        )
        book.add_item(license_page)
        chapters.append(license_page)
    nav = epub.EpubNav(title="সূচি" if bengali else "Contents")
    nav.add_item(style)
    book.add_item(nav)
    book.add_item(epub.EpubNcx())
    book.spine = (["cover"] if cover else []) + ["nav", *chapters]
    epub.write_epub(str(path), book, {"raise_exceptions": True})
