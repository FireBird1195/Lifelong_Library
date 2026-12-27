"""PDF parsing with pypdf: one block per page, for now.

Why page blocks first? A page is the location people already use ("page 42"), every PDF
has pages, and a citation inside one page is easy to verify. Finer blocks (paragraphs,
headings, figures) can come later from a better parser as a *new rendition*; old
citations keep pointing at the page blocks they were made on.

Printed page labels: a PDF may define labels like "xii" or "1" separately from the file
page number. We record them only when the PDF actually defines them, because pypdf
returns "1, 2, 3..." by default and a guessed label is worse than none.

Locked PDFs: many bought e-books are encrypted only to restrict printing or copying, and
open without a password, the way every PDF reader opens them. Those are read normally and
the report says so. A PDF that really needs a password to open is refused with a plain
message: decrypt it with the password first.
"""

import logging
import zlib
from pathlib import Path

import pypdf
from pypdf import PasswordType

from . import ParsedBlock, ParseResult, UnreadableFile

# A page with fewer visible characters than this is probably a scan or an image.
MIN_TEXT_CHARS = 20

# What a damaged file can raise from inside pypdf. Anything else is a bug and should show.
DAMAGE = (pypdf.errors.PyPdfError, ValueError, KeyError, IndexError, TypeError, zlib.error)


def parse_pdf(path: Path) -> ParseResult:
    # pypdf logs what it repairs ("EOF marker not found") to the terminal. Damage that
    # matters reaches you as a plain error or in the import report instead.
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        reader = pypdf.PdfReader(str(path))
        restricted = False
        if reader.is_encrypted:
            if reader.decrypt("") == PasswordType.NOT_DECRYPTED:
                raise PermissionError("this PDF needs a password to open; decrypt it first")
            restricted = True
        has_labels = "/PageLabels" in reader.trailer["/Root"]
        labels = reader.page_labels if has_labels else [None] * len(reader.pages)
        pages = list(reader.pages)
        meta = reader.metadata or {}
    except PermissionError:
        raise
    except DAMAGE as exc:
        raise UnreadableFile(
            f"could not read {Path(path).name}: it may be damaged, incomplete, or not "
            f"really a PDF ({type(exc).__name__})"
        ) from exc

    blocks, empty_pages, failed_pages = [], [], []
    for index, page in enumerate(pages):
        try:
            text = page.extract_text() or ""
        except DAMAGE:
            text = ""  # one broken page must not lose the whole book
            failed_pages.append(index + 1)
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

    total = len(blocks)
    if total == 0:
        raise UnreadableFile(f"{Path(path).name} has no pages")
    report = {
        "pages": total,
        "pages_with_text": total - len(empty_pages),
        "pages_without_text": empty_pages,
        "pages_unreadable": failed_pages,
        "has_printed_labels": has_labels,
        "opened_with_restrictions": restricted,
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
