"""PDF parsing with pypdf: one block per page, for now.

Why page blocks first? A page is the location people already use ("page 42"), every PDF
has pages, and a citation inside one page is easy to verify. Finer blocks (paragraphs,
headings) can come later from a better parser as a *new rendition*; old citations keep
pointing at the page blocks they were made on.

Printed page labels: a PDF may define labels like "xii" or "1" separately from the file
page number. We record them only when the PDF actually defines them, because pypdf
returns "1, 2, 3..." by default and a guessed label is worse than none.
"""

from pathlib import Path

import pypdf

from . import ParsedBlock, ParseResult

# A page with fewer visible characters than this is probably a scan or an image.
MIN_TEXT_CHARS = 20


def parse_pdf(path: Path) -> ParseResult:
    reader = pypdf.PdfReader(str(path))
    if reader.is_encrypted:
        raise PermissionError("this PDF is password-protected; decrypt it first")

    has_labels = "/PageLabels" in reader.trailer["/Root"]
    labels = reader.page_labels if has_labels else [None] * len(reader.pages)

    blocks, empty_pages = [], []
    for index, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        if len("".join(text.split())) < MIN_TEXT_CHARS:
            empty_pages.append(index + 1)
        blocks.append(
            ParsedBlock(
                seq=index + 1,
                kind="page",
                text=text,
                file_page=index + 1,
                printed_label=labels[index],
            )
        )

    meta = reader.metadata or {}
    total = len(blocks)
    report = {
        "pages": total,
        "pages_with_text": total - len(empty_pages),
        "pages_without_text": empty_pages,
        "has_printed_labels": has_labels,
        "status": "ready"
        if not empty_pages
        else ("partial" if len(empty_pages) < total else "no_text"),
    }
    return ParseResult(
        parser="pypdf",
        parser_version=pypdf.__version__,
        options={"block": "page", "min_text_chars": MIN_TEXT_CHARS},
        blocks=blocks,
        title=_clean(meta.get("/Title")),
        author=_clean(meta.get("/Author")),
        report=report,
    )


def _clean(value) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    return None if text.lower() in {"", "anonymous", "unknown", "untitled"} else text
