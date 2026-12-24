"""Reading pages that are pictures: OCR for scanned pages, as a new rendition.

Some PDF pages have no text layer: a scanned book, or a printed e-book whose chapter
openers are images. Import reports them ("no text on pages 20-21, ..."). ``lib ocr``
reads those pages with optical character recognition and saves the result as a **new
rendition** of the same edition: the original file is untouched, earlier renditions and
the citations made on them stay as they were, and search moves to the new one.

The engine is RapidOCR (Apache 2.0), which runs PaddleOCR's detection and recognition
models through ONNX Runtime, the same runtime meaning search uses: no PyTorch and no
download, because the models ship inside the package. pypdfium2 (the PDF engine of
Chrome) draws each page as an image first.

OCR text can be wrong ("rn0ney" for "money", a wrong digit), so it is marked: search
results and citations from OCR pages say "read by OCR from an image", and lines the
engine is unsure of are left out rather than guessed.

Install with ``uv sync --extra ocr``.
"""

import json
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .archive import Library
from .parsers import ParsedBlock, ParseResult

SCALE = 2.0  # pixels per PDF point: 2 is about 144 dots per inch, enough for book text
MIN_LINE_CONFIDENCE = 0.6  # lines the engine is less sure of are dropped, not guessed
MIN_TEXT_CHARS = 20  # as in the PDF parser: less than this counts as no text
PDF_PARSERS = {"pypdf"}
INSTALL_HINT = "OCR is not installed; run: uv sync --extra ocr"


class OcrError(RuntimeError):
    """OCR could not run; the message says why and what to do."""


def engine_name() -> str:
    try:
        return f"rapidocr-onnxruntime {version('rapidocr-onnxruntime')}"
    except PackageNotFoundError as exc:
        raise OcrError(INSTALL_HINT) from exc


def _engine():
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise OcrError(INSTALL_HINT) from exc
    return RapidOCR()


def with_step(parser: str, step: str) -> str:
    """'pypdf' -> 'pypdf+ocr'; a step already in the name is not repeated."""
    parts = parser.split("+")
    return parser if step in parts else "+".join([*parts, step])


def lines_in_reading_order(found: list) -> list[tuple[str, float]]:
    """RapidOCR's (box, text, confidence) results, joined into lines top to bottom.

    Boxes whose vertical middles are within half a line height of each other are on the
    same line and are read left to right.
    """
    items = []
    for box, text, confidence in found:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), text, confidence))
    items.sort(key=lambda i: (i[0], i[2]))
    lines: list[list[tuple]] = []
    for item in items:
        if lines and abs(item[0] - lines[-1][0][0]) < max(item[1], lines[-1][0][1]) / 2:
            lines[-1].append(item)
        else:
            lines.append([item])
    out = []
    for line in lines:
        line.sort(key=lambda i: i[2])
        kept = [i for i in line if i[4] >= MIN_LINE_CONFIDENCE]
        if kept:
            text = " ".join(i[3].strip() for i in kept if i[3].strip())
            out.append((text, sum(i[4] for i in kept) / len(kept)))
    return out


def read_pages(pdf_path: Path, pages: list[int], progress: Callable | None = None) -> dict:
    """{file page: (text, mean confidence)} for the given 1-based pages."""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise OcrError(INSTALL_HINT) from exc
    engine = _engine()
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        out = {}
        for done, number in enumerate(pages, start=1):
            bitmap = pdf[number - 1].render(scale=SCALE)
            found, _ = engine(bitmap.to_numpy())
            lines = lines_in_reading_order(found or [])
            text = "\n".join(t for t, _ in lines)
            confidence = sum(c for _, c in lines) / len(lines) if lines else 0.0
            out[number] = (text, round(confidence, 3))
            if progress:
                progress(done, len(pages))
        return out
    finally:
        pdf.close()


def ocr_edition(
    lib: Library,
    edition_id: str,
    pages: list[int] | None = None,
    progress: Callable | None = None,
) -> dict:
    """Read an edition's pages without text by OCR and make that the searched rendition.

    ``pages`` defaults to every page the current rendition has no text on. Returns what
    was read: pages with text now, pages still empty, and the mean confidence.
    """
    edition = lib.conn.execute("SELECT * FROM live_edition WHERE id = ?", (edition_id,)).fetchone()
    if edition is None:
        raise OcrError(f"no edition {edition_id}")
    current = lib.latest_rendition(edition_id)
    if current["parser"].split("+")[0] not in PDF_PARSERS:
        raise OcrError("OCR reads PDF pages; this edition is not a PDF")
    report = json.loads(current["report_json"])
    options = json.loads(current["options_json"])
    blocks = lib.conn.execute(
        "SELECT * FROM block WHERE rendition_id = ? ORDER BY seq", (current["id"],)
    ).fetchall()
    if pages is None:
        pages = list(report.get("pages_without_text", []))
    pages = sorted(set(pages))
    known = {b["file_page"] for b in blocks if b["kind"] == "page"}
    if not pages:
        return {"read": [], "still_empty": [], "confidence": None, "rendition_id": None}
    if missing := [p for p in pages if p not in known]:
        raise OcrError(f"the edition has no page {missing[0]}")

    name = engine_name()
    found = read_pages(lib.blobs.path_for(edition["blob_sha256"]), pages, progress)
    earlier = dict(report.get("ocr_confidence", {}))
    read = {p: v for p, v in found.items() if len("".join(v[0].split())) >= MIN_TEXT_CHARS}
    if not read:  # nothing new: keep the current rendition rather than copy it
        return {"read": [], "still_empty": pages, "confidence": None, "rendition_id": None}
    new_blocks = [
        ParsedBlock(
            seq=b["seq"],
            kind=b["kind"],
            text=read[b["file_page"]][0]
            if b["kind"] == "page" and b["file_page"] in read
            else b["text"],
            file_page=b["file_page"],
            printed_label=b["printed_label"],
            start_ms=b["start_ms"],
            end_ms=b["end_ms"],
            region=json.loads(b["region"]) if b["region"] else None,
            detail=json.loads(b["detail"]) if b["detail"] else None,
        )
        for b in blocks
    ]
    ocr_pages = sorted(set(report.get("ocr_pages", [])) | set(read))
    still_empty = [p for p in report.get("pages_without_text", []) if p not in read]
    earlier.update({str(p): v[1] for p, v in read.items()})
    report.update(
        pages_without_text=still_empty,
        pages_with_text=report.get("pages", len(known)) - len(still_empty),
        ocr_pages=ocr_pages,
        ocr_confidence=earlier,
    )
    options = {**options, "ocr": {"engine": name, "scale": SCALE, "pages": ocr_pages}}
    parsed = ParseResult(
        parser=with_step(current["parser"], "ocr"),
        parser_version=current["parser_version"],
        options=options,
        blocks=new_blocks,
        report=report,
    )
    rendition_id = lib.add_derived_rendition(edition_id, parsed)
    return {
        "read": sorted(read),
        "still_empty": [p for p in pages if p not in read],
        "confidence": sum(v[1] for v in read.values()) / len(read),
        "rendition_id": rendition_id,
    }
