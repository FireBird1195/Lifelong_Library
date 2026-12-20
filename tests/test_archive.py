"""Importing files: idempotent, atomic, honest about what it could read."""

import pytest

from lifelong.archive import Library


def test_import_records_pages(lib, edition_a):
    receipt = lib.add_file(edition_a, title="Window functions")
    assert receipt.status == "ready"
    assert receipt.pages == 3
    works = lib.works()
    assert [w["title"] for w in works] == ["Window functions"]
    assert works[0]["active_edition"] == receipt.edition_id


def test_importing_twice_changes_nothing(lib, edition_a):
    first = lib.add_file(edition_a)
    second = lib.add_file(edition_a)
    assert second.status == "reused"
    assert second.edition_id == first.edition_id
    counts = [
        lib.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("work", "edition", "rendition", "block")
    ]
    assert counts == [1, 1, 1, 3]


def test_new_edition_becomes_active(lib, edition_a, edition_b):
    a = lib.add_file(edition_a, label="A")
    b = lib.add_file(edition_b, work_id=a.work_id, label="B")
    assert b.work_id == a.work_id
    assert [e["label"] for e in lib.editions(a.work_id)] == ["A", "B"]
    assert lib.works()[0]["active_edition"] == b.edition_id


def test_blank_page_is_reported(lib, blank_page_pdf):
    receipt = lib.add_file(blank_page_pdf)
    assert receipt.status == "partial"
    assert receipt.pages_without_text == [4]


def test_failed_parse_records_nothing(lib, tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7 this is not really a pdf")
    with pytest.raises(Exception):  # noqa: B017 - pypdf raises several error types here
        lib.add_file(broken)
    assert lib.conn.execute("SELECT count(*) FROM work").fetchone()[0] == 0


def test_unknown_file_type_is_refused(lib, tmp_path):
    other = tmp_path / "notes.xyz"
    other.write_text("hello")
    with pytest.raises(ValueError, match="no parser"):
        lib.add_file(other)


def test_deleted_work_disappears(lib, edition_a):
    receipt = lib.add_file(edition_a)
    lib.delete_work(receipt.work_id, "test")
    assert lib.works() == []
    assert lib.editions(receipt.work_id) == []


def test_library_reopens(tmp_path, edition_a):
    with Library(tmp_path / "home") as lib:
        receipt = lib.add_file(edition_a)
    with Library(tmp_path / "home") as lib:
        assert lib.works()[0]["id"] == receipt.work_id
