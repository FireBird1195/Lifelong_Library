from pathlib import Path

import pypdf
import pytest

from lifelong import archive
from lifelong.archive import Library
from lifelong.parsers import ParsedBlock, ParseResult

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


def _text_parser(path: Path) -> ParseResult:
    pages = path.read_text(encoding="utf-8").split("\f")
    blocks = [
        ParsedBlock(seq=i + 1, kind="page", text=t, file_page=i + 1) for i, t in enumerate(pages)
    ]
    return ParseResult("test-text", "1", {}, blocks, title=path.stem, report={"pages": len(pages)})


@pytest.fixture
def add_pages(monkeypatch, tmp_path):
    """add_pages(lib, name, *pages) adds a work whose pages are the given texts."""
    monkeypatch.setitem(archive.PARSERS, ".txt", ("text/plain", _text_parser))

    def add(lib: Library, name: str, *pages: str):
        source = tmp_path / f"{name}.txt"
        source.write_text("\f".join(pages), encoding="utf-8")
        return lib.add_file(source)

    return add
