"""Showing a table or figure as it looks on its page (edge case G2).

``lib layout`` records where on the page each table and figure is (its region, in PDF
points from the top left). ``crop`` renders that part of the page to a PNG, so a chart
can be seen, not just its caption. Pictures without a caption are never blocks, so a
cover or a logo can never be shown as evidence.

Rendering needs pypdfium2 and Pillow, which come with the ``ocr`` extra.
"""

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

SCALE = 2.0  # 144 dots per inch: sharp on screen, small on disk
PAD = 4.0  # points of margin around it, so a border line at its edge is kept


class FigureError(ValueError):
    """No such table or figure, more than one fits, or it cannot be shown."""


@dataclass
class Found:
    block_id: int
    kind: str
    label: str | None
    file_page: int
    region: dict
    blob_sha256: str
    edition_id: str
    caption: str = ""

    @property
    def name(self) -> str:
        return self.label or f"the {self.kind} on file page {self.file_page}"


def find(
    conn: sqlite3.Connection,
    edition_id: str,
    what: str | None = None,
    page: int | None = None,
) -> Found:
    """The one table or figure called ``what`` (and/or on ``page``) in the edition's
    latest reading of its tables (``lib layout``)."""
    if what is None and page is None:
        raise FigureError('say which one: a label such as "Figure 2", or --page')
    rows = conn.execute(
        "SELECT b.id, b.kind, b.file_page, b.region, b.detail, e.blob_sha256, e.id AS edition"
        " FROM block b JOIN rendition r ON r.id = b.rendition_id"
        " JOIN live_edition e ON e.id = r.edition_id"
        " WHERE e.id = ? AND b.kind IN ('table', 'figure') AND b.region IS NOT NULL"
        " AND r.id = (SELECT r2.id FROM rendition r2 JOIN block b2 ON b2.rendition_id = r2.id"
        "   WHERE r2.edition_id = e.id AND b2.kind IN ('table', 'figure')"
        "   ORDER BY r2.created_at DESC, r2.rowid DESC LIMIT 1)"
        " ORDER BY b.seq",
        (edition_id,),
    ).fetchall()
    if not rows:
        raise FigureError(f"no tables or figures known for {edition_id}; run: lib layout")
    wanted = _normal(what) if what else None
    fits = [
        r
        for r in rows
        if (page is None or r["file_page"] == page)
        and (wanted is None or _normal(json.loads(r["detail"] or "{}").get("label")) == wanted)
    ]
    if len(fits) != 1:
        known = ", ".join(
            f"{json.loads(r['detail'] or '{}').get('label') or r['kind']} (page {r['file_page']})"
            for r in rows
        )
        problem = "nothing fits" if not fits else f"{len(fits)} fit; add --page"
        raise FigureError(f"{problem}. Known here: {known}")
    r = fits[0]
    return Found(
        block_id=r["id"],
        kind=r["kind"],
        label=json.loads(r["detail"] or "{}").get("label"),
        caption=json.loads(r["detail"] or "{}").get("caption") or "",
        file_page=r["file_page"],
        region=json.loads(r["region"]),
        blob_sha256=r["blob_sha256"],
        edition_id=r["edition"],
    )


def by_block(conn: sqlite3.Connection, block_id: int) -> Found:
    """The table or figure that a block is (for a citation that points at one)."""
    r = conn.execute(
        "SELECT b.id, b.kind, b.file_page, b.region, b.detail, e.blob_sha256, e.id AS edition"
        " FROM block b JOIN rendition r ON r.id = b.rendition_id"
        " JOIN live_edition e ON e.id = r.edition_id WHERE b.id = ?",
        (block_id,),
    ).fetchone()
    if r is None or r["kind"] not in ("table", "figure") or not r["region"]:
        raise FigureError("that citation is not of a table or figure")
    return Found(
        block_id=r["id"],
        kind=r["kind"],
        label=json.loads(r["detail"] or "{}").get("label"),
        caption=json.loads(r["detail"] or "{}").get("caption") or "",
        file_page=r["file_page"],
        region=json.loads(r["region"]),
        blob_sha256=r["blob_sha256"],
        edition_id=r["edition"],
    )


def _normal(label: str | None) -> str | None:
    return " ".join(label.lower().replace("fig.", "figure").split()) if label else None


CAPTION_NEAR = 40.0  # points: a caption this close above or below belongs to the region
CAPTION_CHARS = 40  # its first words are enough to find it, even if it wraps


def _caption_box(page, height: float, caption: str, region: dict) -> tuple | None:
    """Where the caption's first line is on the page (top-left points), if near the region."""
    words = " ".join(caption.split())[:CAPTION_CHARS]
    if not words:
        return None
    text = page.get_textpage()
    try:
        search = text.search(words, match_case=False)
        while (found := search.get_next()) is not None:
            start, count = found
            boxes = [text.get_charbox(i) for i in range(start, start + count)]
            left = min(b[0] for b in boxes)
            right = max(b[2] for b in boxes)
            top = height - max(b[3] for b in boxes)
            bottom = height - min(b[1] for b in boxes)
            if region["y0"] - CAPTION_NEAR <= bottom and top <= region["y1"] + CAPTION_NEAR:
                return left, top, right, bottom
    finally:
        text.close()
    return None


def crop(pdf_path: Path, file_page: int, region: dict, out: Path, caption: str = "") -> Path:
    """Render ``region`` of ``file_page`` to a PNG at ``out``, with its caption if near.

    The caption is found on the page itself, so the picture shows the words the book
    prints, and a caption line is never cut in half at the edge of the region.
    """
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise FigureError("showing figures needs the ocr extra: uv sync --extra ocr") from exc
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        if not 1 <= file_page <= len(pdf):
            raise FigureError(f"the file has no page {file_page}")
        page = pdf[file_page - 1]
        width, height = page.get_size()
        image = page.render(scale=SCALE).to_pil()
        x0, y0, x1, y1 = region["x0"], region["y0"], region["x1"], region["y1"]
        if near := _caption_box(page, height, caption, region):
            x0, y0, x1, y1 = min(x0, near[0]), min(y0, near[1]), max(x1, near[2]), max(y1, near[3])
        box = (max(0.0, x0 - PAD), max(0.0, y0 - PAD), min(width, x1 + PAD), min(height, y1 + PAD))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise FigureError("its recorded region is outside the page")
        out.parent.mkdir(parents=True, exist_ok=True)
        image.crop(tuple(round(v * SCALE) for v in box)).save(out)
    finally:
        pdf.close()
    return out


def file_name(found: Found) -> str:
    """'ed_x-p5-figure-1.png': readable, and the same each time, so it is overwritten."""
    slug = re.sub(r"[^a-z0-9]+", "-", found.name.lower()).strip("-")
    return f"{found.edition_id}-p{found.file_page}-{slug}.png"
