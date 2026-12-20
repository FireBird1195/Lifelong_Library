from pathlib import Path

import pypdf
import pytest

from lifelong.archive import Library

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def lib(tmp_path):
    with Library(tmp_path / "home") as library:
        yield library


@pytest.fixture
def edition_a() -> Path:
    return FIXTURES / "edition-A.pdf"


@pytest.fixture
def edition_b() -> Path:
    return FIXTURES / "edition-B.pdf"


@pytest.fixture
def blank_page_pdf(tmp_path, edition_a) -> Path:
    """Edition A with one blank page added at the end, like a scanned page."""
    writer = pypdf.PdfWriter(clone_from=str(edition_a))
    writer.add_blank_page(width=612, height=792)
    path = tmp_path / "with-blank.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    return path


def page_text(lib: Library, edition_id: str, page: int) -> str:
    return lib.conn.execute(
        "SELECT b.text FROM block b JOIN rendition r ON r.id = b.rendition_id"
        " WHERE r.edition_id = ? AND b.file_page = ?",
        (edition_id, page),
    ).fetchone()["text"]
