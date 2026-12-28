"""Read Tesseract TSV once for both output formats."""

from dataclasses import dataclass, field

import pymupdf as pdf


@dataclass
class Line:
    """A detected line with pixel geometry, grouped words and heading status."""

    group: tuple
    x: int
    y: int
    width: int
    height: int
    words: list = field(default_factory=list)
    heading: bool = False

    @property
    def text(self):
        """Join words in OCR reading order."""
        return " ".join(word[2] for word in self.words)


def heading_pair(width, height, lines):
    """Identify a compact title and byline above single-column prose."""
    if len(lines) < 3:
        return False
    title, author = lines[:2]
    return (
        0.03 * height <= author.y - title.y <= 0.075 * height
        and author.width < 0.5 * width
        and all(
            0.04 * height < line.y < 0.2 * height
            and line.width < 0.66 * width
            and abs((line.x + line.width / 2) / width - 0.5) < 0.09
            and any(c.isalpha() for c in line.text)
            for line in (title, author)
        )
    )


def parse(path, chapter):
    """Read cached word boxes and match chapter labels inside the header region."""
    lines = []
    width = height = 0
    for row in path.read_text(encoding="utf8").splitlines():
        fields = row.split("\t", 11)
        x, y, w, h = map(int, fields[6:10])
        if fields[0] == "1":
            width, height = w, h
        elif fields[0] == "4":
            lines.append(Line(tuple(fields[2:4]), x, y, w, h))
        elif fields[0] == "5" and fields[11].strip():
            lines[-1].words.append((x, w, fields[11].strip(), float(fields[10])))
    if not width or not height:
        raise ValueError(f"Invalid OCR cache: {path}")
    lines = [line for line in lines if line.words]
    if chapter:
        if chapter.get("centered") and chapter.get("author") and heading_pair(width, height, lines):
            for line, key in zip(lines[:2], ("title", "author")):
                line.words = [(line.x, line.width, chapter[key], 100)]
                line.heading = True
            return width, height, lines
        candidates = [
            line
            for line in lines
            if (line.y < height * 0.25 or (line is lines[0] and line.text == chapter["title"]))
            and abs((line.x + line.width / 2) / width - 0.5) < 0.13
        ]
        for key, top in (("title", 0.15), ("author", 0.215)):
            label = chapter.get(key)
            if not label:
                continue
            line = next((line for line in candidates if line.text == label), None)
            if line is None and chapter.get("centered"):
                nearby = [line for line in candidates if abs(line.y / height - top) < 0.035]
                line = max(nearby, key=lambda l: l.width, default=None)
                if line is None:
                    line = Line(
                        ("heading", key),
                        int(width * 0.33),
                        int(height * top),
                        int(width * 0.34),
                        int(height * (0.035 if key == "title" else 0.02)),
                    )
                    lines.insert(0 if key == "title" else 1, line)
                    candidates.append(line)
            if line:
                line.words = [(line.x, line.width, label, 100)]
                line.heading = True
                candidates.remove(line)
        if chapter.get("centered"):
            lines = [line for line in lines if line not in candidates]
    return width, height, lines


def paragraphs(height, lines):
    """Join lines in the same paragraph while suppressing headings and page noise."""
    prior = None
    paragraph = ""
    for line in lines:
        text = line.text.strip(" |")
        if line.heading or not text or (line.y > height * 0.94 and text.isdecimal()):
            continue
        if line.height > height * 0.12 or (max(t[3] for t in line.words) < 15 and len(text) < 5):
            continue
        if prior != line.group:
            if prior:
                yield paragraph
            paragraph = text
        else:
            paragraph += ("" if paragraph.endswith("-") else " ") + text
        prior = line.group
    if prior:
        yield paragraph


def template(directory, language):
    """Create a blank OCR document containing MuPDF's Unicode GlyphLessFont."""
    blank = pdf.Pixmap(pdf.csGRAY, (0, 0, 200, 200), 0)
    blank.clear_with(255)
    return pdf.open("pdf", blank.pdfocr_tobytes(language=language, tessdata=str(directory)))


def make_layer(layers, width, height, lines):
    """Fit invisible words to scan coordinates using the font's half-em advance."""
    font = layers[0].get_fonts()[0][0]
    commands = ["q BT 3 Tr /OCR 1 Tf"]
    for line in lines:
        for i, (x, w, text, _) in enumerate(line.words):
            if i + 1 < len(line.words):
                text += " "
                w += max(0, min(line.height * 0.25, line.words[i + 1][0] - x - w))
            encoded = text.encode("utf-16-be")
            advance = 4 * w / len(encoded)
            baseline = height - line.y - line.height * 0.86
            commands.append(
                f"{advance:.4f} 0 0 {line.height} {x} {baseline:.2f} Tm <{encoded.hex()}> Tj"
            )
    commands.append("ET Q")
    layer = layers.new_page(width=width, height=height)
    resources = int(layers.xref_get_key(layer.xref, "Resources")[1].split()[0])
    layers.xref_set_key(resources, "Font", f"<< /OCR {font} 0 R >>")
    stream = layers.get_new_xref()
    layers.update_object(stream, "<<>>")
    layers.update_stream(stream, "\n".join(commands).encode())
    layer.set_contents(stream)
    return layer.number


def overlay(page, layers, number):
    """Place an invisible Form XObject without rewriting shared source resources."""
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        page.show_pdf_page(page.rect, layers, number, rotate=rotation, keep_proportion=False)
    finally:
        if rotation:
            page.set_rotation(rotation)
