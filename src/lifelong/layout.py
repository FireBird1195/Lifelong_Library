"""Tables and figures in PDFs, read with Docling, as blocks you can search and cite.

Text extraction reads a table as a run of numbers: the columns are lost, so a number can
attach to the wrong year (edge case G5). A chart is invisible to search (G1). ``lib layout``
runs Docling, which finds tables and figures on each page with a layout model and
rebuilds each table's rows and columns with a table-structure model (TableFormer). The
cells' text comes from the PDF's own text, not from OCR, so numbers are exact.

The result is a **new rendition** of the same edition: every block of the current one,
unchanged, plus one block per table and per captioned figure, placed after the page it
is on. Earlier citations keep working; search moves to the new rendition.

* A table block's text is its caption, then one line per row, cells joined by " | ".
  Its ``detail`` keeps the cells row by row and how many rows are headers, so a number
  found in it can be cited by its row and column ("Rye, 2012: 8,825").
* A figure block's text is its caption and the words printed inside it (axis labels,
  legend). Pictures without a caption are left out: covers, photos and decoration are
  not evidence (edge case G2).
* ``region`` records where on the page each one is, for showing and citing it later.

Docling is large (it brings PyTorch and about 500 MB of models, downloaded once), so it
is an optional extra: ``uv sync --extra layout``. Nothing else depends on it.
"""

import json
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .archive import Library
from .ocr import with_step
from .parsers import ParsedBlock, ParseResult
from .regions import cell, label_of, table_text

INSTALL_HINT = "tables and figures need Docling; run: uv sync --extra layout"
PDF_PARSERS = {"pypdf"}
LAYOUT_KINDS = ("table", "figure")


class LayoutError(RuntimeError):
    """Layout could not run; the message says why and what to do."""


def installed() -> bool:
    try:
        version("docling")
    except PackageNotFoundError:
        return False
    return True


def engine_name() -> str:
    try:
        return f"docling {version('docling')}"
    except PackageNotFoundError as exc:
        raise LayoutError(INSTALL_HINT) from exc


def _converter():
    try:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
    except ImportError as exc:
        raise LayoutError(INSTALL_HINT) from exc
    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)  # lib ocr does OCR
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def read(pdf_path: Path, progress: Callable | None = None) -> dict[int, list[dict]]:
    """{file page: [table or figure, top to bottom]} as plain dicts, from Docling."""
    doc = _converter().convert(str(pdf_path)).document
    found: dict[int, list[dict]] = {}

    def region(item, page_no: int) -> dict:
        box = item.prov[0].bbox
        height = doc.pages[page_no].size.height
        top_left = box.to_top_left_origin(page_height=height)
        return {
            k: round(v, 1)
            for k, v in zip(
                ("x0", "y0", "x1", "y1"),
                (top_left.l, top_left.t, top_left.r, top_left.b),
                strict=True,
            )
        }

    for table in doc.tables:
        if not table.prov:
            continue
        page = table.prov[0].page_no
        rows = [[cell(c.text) for c in row] for row in table.data.grid]
        rows = [r for r in rows if any(r)]
        if len(rows) < 2:
            continue
        header_rows = 0
        for row in table.data.grid:
            if row and all(c.column_header for c in row):
                header_rows += 1
            else:
                break
        caption = cell(table.caption_text(doc))
        found.setdefault(page, []).append(
            {
                "kind": "table",
                "region": region(table, page),
                "text": table_text(caption, rows),
                "detail": {
                    "label": label_of(caption),
                    "caption": caption,
                    "cells": rows,
                    "header_rows": header_rows,
                },
            }
        )
    for picture in doc.pictures:
        caption = cell(picture.caption_text(doc))
        if not picture.prov or not caption:
            continue  # no caption: a photo, logo or ornament, not evidence (G2)
        page = picture.prov[0].page_no
        inside = []
        for child in picture.children or []:
            item = child.resolve(doc)
            words = cell(getattr(item, "text", ""))
            if words and words != caption:
                inside.append(words)
        text = caption + (f"\nIn the figure: {', '.join(inside)}" if inside else "")
        found.setdefault(page, []).append(
            {
                "kind": "figure",
                "region": region(picture, page),
                "text": text,
                "detail": {"label": label_of(caption), "caption": caption},
            }
        )
    for items in found.values():
        items.sort(key=lambda i: (i["region"]["y0"], i["region"]["x0"]))
    join_continued_tables(found)
    return found


def join_continued_tables(found: dict[int, list[dict]]) -> None:
    """Give a table that runs over a page break its headers and label on the next page.

    The part on the next page is a separate table to Docling, with no caption and often
    no header row, so "rye 2012" could not be read from it. A table is taken as the rest
    of the one before when it comes first on its page, right after a page that ends with
    a table, has no caption of its own and the same number of columns.
    """
    for page in sorted(found):
        before = found.get(page - 1)
        first = found[page][0]
        if not before or first["kind"] != "table" or before[-1]["kind"] != "table":
            continue
        head, rest = before[-1]["detail"], first["detail"]
        header = head["cells"][: head.get("header_rows", 0)]
        if rest.get("caption") or not header or len(rest["cells"][0]) != len(header[0]):
            continue
        cells = rest["cells"]
        if cells[: len(header)] != header:  # the header is not repeated on this page
            cells = header + cells[rest.get("header_rows", 0) :]
        caption = f"{head['caption']} (continued)" if head.get("caption") else ""
        first["detail"] = {
            "label": head.get("label"),
            "caption": caption,
            "cells": cells,
            "header_rows": len(header),
            "continues": page - 1,
        }
        first["text"] = table_text(caption, cells)


def layout_edition(lib: Library, edition_id: str, progress: Callable | None = None) -> dict:
    """Find an edition's tables and figures and make them blocks in a new rendition."""
    edition = lib.conn.execute("SELECT * FROM live_edition WHERE id = ?", (edition_id,)).fetchone()
    if edition is None:
        raise LayoutError(f"no edition {edition_id}")
    current = lib.latest_rendition(edition_id)
    if current["parser"].split("+")[0] not in PDF_PARSERS:
        raise LayoutError("tables and figures are read from PDFs; this edition is not a PDF")
    name = engine_name()
    done = json.loads(current["options_json"]).get("layout", {})
    if done.get("engine") == name:  # this engine already read it: the same result again
        counts = json.loads(current["report_json"]).get("layout", {})
        return {**counts, "rendition_id": None, "already": True}
    found = read(lib.blobs.path_for(edition["blob_sha256"]), progress)
    old = lib.conn.execute(
        "SELECT * FROM block WHERE rendition_id = ? ORDER BY seq", (current["id"],)
    ).fetchall()
    blocks: list[ParsedBlock] = []
    for b in old:
        if b["kind"] in LAYOUT_KINDS:
            continue  # an earlier layout run: replaced by this one
        blocks.append(
            ParsedBlock(
                seq=len(blocks) + 1,
                kind=b["kind"],
                text=b["text"],
                file_page=b["file_page"],
                printed_label=b["printed_label"],
                start_ms=b["start_ms"],
                end_ms=b["end_ms"],
            )
        )
        if b["kind"] == "page":
            for item in found.get(b["file_page"], []):
                blocks.append(
                    ParsedBlock(
                        seq=len(blocks) + 1,
                        kind=item["kind"],
                        text=item["text"],
                        file_page=b["file_page"],
                        printed_label=b["printed_label"],
                        region=item["region"],
                        detail=item["detail"],
                    )
                )
    tables = sum(1 for b in blocks if b.kind == "table")
    figures = sum(1 for b in blocks if b.kind == "figure")
    summary = {"tables": tables, "figures": figures, "rendition_id": None}
    if not tables and not figures:
        return summary
    report = json.loads(current["report_json"])
    report.update(layout={"tables": tables, "figures": figures})
    options = json.loads(current["options_json"])
    options["layout"] = {"engine": name, "ocr": False}
    parsed = ParseResult(
        parser=with_step(current["parser"], "layout"),
        parser_version=current["parser_version"],
        options=options,
        blocks=blocks,
        report=report,
    )
    summary["rendition_id"] = lib.add_derived_rendition(edition_id, parsed)
    return summary
