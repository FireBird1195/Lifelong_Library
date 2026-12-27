"""Builds a persona's shelf: real files, in the format each source would have.

Every text is invented, so the files can be made on any computer, in a public repository.
"""

import re
import zipfile
from html import escape
from pathlib import Path

from fpdf import FPDF

PAGE = (148, 210)  # A5, in millimetres
BROKEN = {
    "not-a-pdf": b"This is a shopping list, not a PDF.\nMilk, bread, string.\n",
    "cut-off-pdf": b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
    "empty": b"",
}


def build(item: dict, folder: Path) -> Path:
    """Write one shelf item to ``folder`` and return its path."""
    kind = item.get("format", "pdf")
    if kind == "broken":
        path = folder / item["file"]
        path.write_bytes(BROKEN[item["how"]])
        return path
    if "repeat" in item:  # length matters, and a file of tests should stay readable
        item = {**item, "pages": [text.strip() * item["repeat"] for text in item["pages"]]}
    suffix = "pdf" if kind == "scan" else kind
    path = folder / item.get("file", f"{item['key']}.{suffix}")
    {"pdf": _pdf, "scan": _scan, "epub": _epub, "html": _html, "srt": _srt}[kind](item, path)
    return path


def _pdf(item: dict, path: Path) -> None:
    pdf = FPDF(format=PAGE)
    pdf.set_auto_page_break(False)
    if not item.get("untitled"):
        pdf.set_title(item["title"])
        if item.get("author"):
            pdf.set_author(item["author"])
    for i, text in enumerate(item["pages"]):
        pdf.add_page()
        if i == 0 and "printed_from" in item:  # the page numbers printed in the book
            pdf.set_page_label(label_style="D", label_start=item["printed_from"])
        pdf.set_font("Helvetica", size=10)
        pdf.multi_cell(0, 5, text.strip())
        if pdf.get_y() > pdf.h - 8:
            raise ValueError(f"{item['key']}: a page is too long to fit: {text[:40]!r}")
    pdf.output(str(path))


def _scan(item: dict, path: Path) -> None:
    """A PDF of pictures: the words can be seen but not selected, like a scanned letter."""
    from PIL import Image, ImageDraw, ImageFont

    pdf = FPDF(format=PAGE)
    pdf.set_auto_page_break(False)
    font = ImageFont.load_default(size=30)
    for i, text in enumerate(item["pages"]):
        image = Image.new("L", (1240, 1748), 255)
        ImageDraw.Draw(image).multiline_text((90, 120), text.strip(), fill=0, font=font, spacing=16)
        picture = path.with_name(f"{path.stem}-{i}.png")
        image.save(picture)
        pdf.add_page()
        pdf.image(str(picture), 0, 0, pdf.w, pdf.h)
    pdf.output(str(path))


def _paragraphs(text: str) -> str:
    return "".join(f"<p>{escape(p.strip())}</p>" for p in text.strip().split("\n\n"))


def _html(item: dict, path: Path) -> None:
    parts = "".join(
        f"<h2>{escape(heading)}</h2>{_paragraphs(text)}"
        for heading, text in zip(item["headings"], item["pages"], strict=True)
    )
    author = f"<meta name='author' content='{escape(item['author'])}'>" if "author" in item else ""
    path.write_text(
        f"<!DOCTYPE html><html lang='{item.get('lang', 'en')}'><head><meta charset='utf-8'>"
        f"<title>{escape(item['title'])}</title>{author}</head>"
        f"<body><article>{parts}</article></body></html>",
        encoding="utf-8",
    )


def _epub(item: dict, path: Path) -> None:
    names = [f"c{i}" for i in range(1, len(item["pages"]) + 1)]
    manifest = "".join(
        f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>' for n in names
    )
    spine = "".join(f'<itemref idref="{n}"/>' for n in names)
    links = "".join(
        f'<li><a href="{n}.xhtml">{escape(h)}</a></li>'
        for n, h in zip(names, item["headings"], strict=True)
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0"'
            ' xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="b.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        z.writestr(
            "b.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{escape(item['title'])}</dc:title>"
            f"<dc:creator>{escape(item.get('author', ''))}</dc:creator></metadata><manifest>"
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml"'
            f' properties="nav"/>{manifest}</manifest><spine>{spine}</spine></package>',
        )
        z.writestr(
            "nav.xhtml",
            '<html xmlns:epub="http://www.idpf.org/2007/ops"><body>'
            f'<nav epub:type="toc"><ol>{links}</ol></nav></body></html>',
        )
        for name, heading, text in zip(names, item["headings"], item["pages"], strict=True):
            z.writestr(
                f"{name}.xhtml",
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head>'
                f"<body><h1>{escape(heading)}</h1>{_paragraphs(text)}</body></html>",
            )


def _srt(item: dict, path: Path) -> None:
    """Captions: ``cues`` is a list of [start, end, words] with times as mm:ss. The words are
    cut into sentences, each on the screen for its share of the time, as in a real file."""
    out, number = [], 0
    for start, end, words in item["cues"]:
        sentences = re.findall(r"\S[^.?!]*[.?!]", " ".join(words.split()))
        at, last = _seconds(start), _seconds(end)
        each = (last - at) / sum(map(len, sentences))
        for sentence in sentences:
            number += 1
            until = at + each * len(sentence)
            out += [str(number), f"{_stamp(at)} --> {_stamp(until)}", sentence, ""]
            at = until
    path.write_text("\n".join(out), encoding="utf-8")


def _seconds(clock: str) -> float:
    minutes, seconds = clock.split(":")
    return int(minutes) * 60 + int(seconds)


def _stamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
