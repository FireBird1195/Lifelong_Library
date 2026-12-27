"""Bad, locked and unusual files: plain messages, nothing left behind (docs/limits.md)."""

import os
import time

import pypdf
import pytest

from lifelong import archive
from lifelong import search as searching
from lifelong.parsers import UnreadableFile


def files_in_store(lib) -> list:
    return [p for p in lib.blobs.root.rglob("*") if p.is_file()]


def write(path, data: bytes):
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    "name, data",
    [
        ("truncated.pdf", None),  # the first 900 bytes of a real PDF
        ("notes.pdf", b"hello, this is not a PDF\n" * 10),
        ("empty.pdf", b""),
    ],
)
def test_damaged_files_are_refused_plainly_and_leave_nothing(lib, tmp_path, edition_a, name, data):
    path = write(tmp_path / name, data if data is not None else edition_a.read_bytes()[:900])
    with pytest.raises(UnreadableFile, match="could not read") as refused:
        lib.add_file(path)
    assert name in str(refused.value)  # the file you added, not the stored copy's hash
    assert files_in_store(lib) == []
    assert lib.conn.execute("SELECT count(*) FROM blob").fetchone()[0] == 0


def encrypted(tmp_path, edition_a, user_password: str, algorithm: str):
    writer = pypdf.PdfWriter(clone_from=str(edition_a))
    writer.encrypt(user_password=user_password, owner_password="owner", algorithm=algorithm)
    path = tmp_path / f"locked-{algorithm}-{bool(user_password)}.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    return path


@pytest.mark.parametrize("algorithm", ["RC4-128", "AES-128", "AES-256"])
def test_copy_restricted_pdfs_open_without_a_password(lib, tmp_path, edition_a, algorithm):
    """Many bought e-books are encrypted only against copying; every PDF reader opens them."""
    receipt = lib.add_file(encrypted(tmp_path, edition_a, "", algorithm))
    assert receipt.status == "ready" and receipt.restricted
    assert "opened without a password" in receipt.summary()
    assert searching.search(lib.conn, "ROW_NUMBER()")[0].exact


def test_pdfs_that_need_a_password_are_refused_and_leave_nothing(lib, tmp_path, edition_a):
    with pytest.raises(PermissionError, match="needs a password"):
        lib.add_file(encrypted(tmp_path, edition_a, "secret", "AES-256"))
    assert files_in_store(lib) == []


def test_F2_one_broken_page_does_not_lose_the_book(lib, edition_a, monkeypatch):
    real = pypdf.PageObject.extract_text

    def flaky(page, *args, **kwargs):
        if page.page_number == 1:  # the second page (numbered from 0)
            raise pypdf.errors.PdfReadError("broken content stream")
        return real(page, *args, **kwargs)

    monkeypatch.setattr(pypdf.PageObject, "extract_text", flaky)
    receipt = lib.add_file(edition_a)
    assert receipt.status == "partial" and 2 in receipt.pages_without_text
    report = lib.latest_rendition(receipt.edition_id)["report_json"]
    assert '"pages_unreadable": [2]' in report


def test_a_full_disk_is_refused_before_copying(lib, edition_a, monkeypatch):
    class Usage:
        free = 10 * 2**20  # 10 MB

    monkeypatch.setattr(archive.shutil, "disk_usage", lambda _: Usage())
    with pytest.raises(archive.NotEnoughSpace, match="not enough free disk space"):
        lib.add_file(edition_a)
    assert files_in_store(lib) == []


def test_files_left_by_a_crash_are_found_and_cleaned(lib, tmp_path, edition_a, edition_b):
    kept = lib.add_file(edition_a)
    sha, _, _ = lib.blobs.put(edition_b)  # copied, then the import "crashed" before recording
    leftover = lib.blobs.path_for(sha)
    assert lib.unrecorded_files() == []  # too fresh: an import may still be running
    old = time.time() - 2 * archive.ORPHAN_MIN_AGE_S
    os.utime(leftover, (old, old))
    assert lib.unrecorded_files() == [leftover]
    assert lib.clean() == [leftover] and not leftover.exists()
    assert lib.blobs.verify(kept.sha256)  # a recorded file is never touched


def test_page_ranges_read_like_a_person_wrote_them():
    assert archive.page_ranges([7, 1, 2, 3, 5, 8]) == "1-3, 5, 7-8"
    assert archive.page_ranges([4]) == "4"


# ---- copyright and contents pages --------------------------------------------------------

COPYRIGHT = "First published in 2020.\nCopyright © Jane Doe\nISBN 978-0-00-000000-0\n"
CONTENTS = "Contents\nIntroduction ........ 1\nChapter One ........ 9\nChapter Two ..... 27\n"
CONTENTS += "Chapter Three ...... 41\nChapter Four ...... 58\nIndex ...... 201\n"
CHAPTER = "Chapter Two\nA house is not an asset if it takes money out of your pocket every month.\n"


def test_front_matter_is_recognised_narrowly():
    assert searching.is_front_matter(COPYRIGHT)
    assert searching.is_front_matter(CONTENTS)
    assert not searching.is_front_matter(CHAPTER)
    assert not searching.is_front_matter("The copyright on this song expired in 1990.\n")


SEED_TABLE = """Table 4. Seed rate, kilograms per hectare
Crop: dry ground, average ground, wet ground
Barley: 140, 165, 190
Oats: 130, 150, 175
Wheat: 160, 180, 210
Sow at the higher rate if the seed is more than a year old.
"""
INDEX = "Index\nanchoring, 12, 45\nbonus, 88\nnegotiation, 30–41\nraise, 77\nsalary, 12, 45, 78\n"
LIST_OF_TABLES = "Tables\nTable 1. Seed rates ...... 14\nTable 2. Slurry ...... 22\n"
LIST_OF_TABLES += "Table 3. Yields ...... 31\nTable 4. Prices ...... 40\nTable 5. Costs ...... 52\n"


def test_a_table_is_not_taken_for_a_contents_page():
    """Persona finding 2.2: lib ask leaves front matter out, so Tom's seed table was never
    answered from."""
    assert not searching.is_front_matter(SEED_TABLE)
    assert not searching.is_front_matter(SEED_TABLE.replace("Table 4.", "Seed rates."))
    assert searching.is_front_matter(INDEX)
    assert searching.is_front_matter(LIST_OF_TABLES)


def test_front_matter_ranks_after_the_real_text_but_stays_searchable(lib, tmp_path, monkeypatch):
    from lifelong.parsers import ParsedBlock, ParseResult

    pages = [COPYRIGHT + "Published by House Books, London\n", CONTENTS, CHAPTER]

    def parse(_path):
        blocks = [ParsedBlock(i + 1, "page", text, i + 1) for i, text in enumerate(pages)]
        return ParseResult("fake", "0", {}, blocks, title="Fake book")

    monkeypatch.setitem(archive.PARSERS, ".txt", ("text/plain", parse))
    lib.add_file(write(tmp_path / "book.txt", b"x"))
    hits = searching.search(lib.conn, "house")
    assert [h.file_page for h in hits] == [3, 1]  # the chapter, then the copyright page
    assert hits[1].front_matter and not hits[0].front_matter
    chapter = searching.search(lib.conn, "Chapter Two")
    assert chapter[0].file_page == 3 and chapter[-1].file_page == 2


def test_a_damaged_pdf_is_reported_quietly_by_its_own_name(lib, tmp_path, edition_a, capfd):
    path = write(tmp_path / "my book.pdf", edition_a.read_bytes()[:900])
    with pytest.raises(UnreadableFile) as refused:
        lib.add_file(path)
    assert str(refused.value).startswith("could not read my book.pdf:")
    captured = capfd.readouterr()
    assert "EOF marker" not in captured.err + captured.out  # pypdf's repair notes stay quiet
