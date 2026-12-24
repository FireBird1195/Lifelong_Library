"""OCR for picture-only PDF pages: a new rendition, marked as read from an image.

The scanned PDF here is drawn by the test: invented sentences rendered as pictures, so
the PDF has no text layer at all, like a scanned book.
"""

import os

import pytest
from typer.testing import CliRunner

from lifelong import anchors, quality
from lifelong import ocr as ocrs
from lifelong import search as searching
from lifelong.cli import app

if os.environ.get("CI"):  # CI installs every extra: a skip there would hide these tests
    import rapidocr_onnxruntime  # noqa: F401
pytest.importorskip("rapidocr_onnxruntime")
pytest.importorskip("pypdfium2")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402  (installed with the ocr extra)

LINES = ["Healthy soil grows healthy plants.", "Feed the soil and not the plant."]


@pytest.fixture
def scan(tmp_path):
    """A two-page PDF of pictures: page 1 shows two lines of text, page 2 is blank."""
    font = ImageFont.load_default(size=44)
    written = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(written)
    for i, line in enumerate(LINES):
        draw.text((120, 200 + 90 * i), line, fill="black", font=font)
    blank = Image.new("RGB", (1240, 1754), "white")
    path = tmp_path / "scanned.pdf"
    written.save(path, save_all=True, append_images=[blank], resolution=150)
    return path


def test_a_scan_has_no_text_until_it_is_read(lib, scan):
    receipt = lib.add_file(scan)
    assert receipt.status == "no_text"
    result = ocrs.ocr_edition(lib, receipt.edition_id)
    assert result["read"] == [1] and result["still_empty"] == [2]
    assert result["confidence"] > 0.8
    text = lib.conn.execute(
        "SELECT b.text FROM block b WHERE b.rendition_id = ? AND b.file_page = 1",
        (result["rendition_id"],),
    ).fetchone()[0]
    assert text.splitlines() == LINES


def test_the_original_rendition_is_kept_and_search_moves_to_the_new_one(lib, scan):
    receipt = lib.add_file(scan)
    before = lib.latest_rendition(receipt.edition_id)["id"]
    after = ocrs.ocr_edition(lib, receipt.edition_id)["rendition_id"]
    assert lib.conn.execute("SELECT count(*) FROM rendition").fetchone()[0] == 2
    assert (
        lib.conn.execute(
            "SELECT rendition_id FROM active_rendition WHERE edition_id = ?",
            (receipt.edition_id,),
        ).fetchone()[0]
        == after
        != before
    )
    hit = searching.search(lib.conn, "feed the soil")[0]
    assert hit.exact and hit.low_quality == quality.OCR_REASON


def test_a_quote_from_an_ocr_page_pins_and_is_marked(lib, scan):
    receipt = lib.add_file(scan)
    ocrs.ocr_edition(lib, receipt.edition_id)
    anchor = anchors.pin(lib.conn, receipt.edition_id, 1, "Feed the soil")
    block_id = lib.conn.execute("SELECT block_id FROM anchor WHERE id = ?", (anchor,)).fetchone()
    assert quality.read_by_ocr(lib.conn, block_id[0])
    assert anchors.resolve(lib.conn, anchor).status == "ok"


def test_reading_again_with_nothing_left_changes_nothing(lib, scan):
    receipt = lib.add_file(scan)
    ocrs.ocr_edition(lib, receipt.edition_id)
    assert ocrs.ocr_edition(lib, receipt.edition_id, pages=[])["rendition_id"] is None
    again = ocrs.ocr_edition(lib, receipt.edition_id)  # page 2 is still blank
    assert again["rendition_id"] is None and again["still_empty"] == [2]
    assert lib.conn.execute("SELECT count(*) FROM rendition").fetchone()[0] == 2


def test_only_pdfs_and_real_pages_are_read(lib, scan, tmp_path):
    receipt = lib.add_file(scan)
    with pytest.raises(ocrs.OcrError, match="no page 9"):
        ocrs.ocr_edition(lib, receipt.edition_id, pages=[9])
    with pytest.raises(ocrs.OcrError, match="no edition"):
        ocrs.ocr_edition(lib, "ed_missing")


def test_lines_are_read_top_to_bottom_and_unsure_ones_dropped():
    found = [
        ([[300, 100], [500, 100], [500, 130], [300, 130]], "world", 0.95),
        ([[10, 102], [200, 102], [200, 128], [10, 128]], "hello", 0.97),
        ([[10, 200], [300, 200], [300, 230], [10, 230]], "second line", 0.9),
        ([[10, 300], [300, 300], [300, 330], [10, 330]], "sm#dge", 0.2),
    ]
    assert [t for t, _ in ocrs.lines_in_reading_order(found)] == ["hello world", "second line"]


def test_the_ocr_command(scan, tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    added = runner.invoke(app, ["add", str(scan)])
    edition = next(w for w in added.output.split() if w.startswith("ed_")).rstrip(",")
    assert f"lib ocr {edition}" in added.output
    out = runner.invoke(app, ["ocr", edition])
    assert out.exit_code == 0, out.output
    assert "read 1 page(s) by OCR: 1" in out.output and "no text found on: 2" in out.output
    found = runner.invoke(app, ["search", "feed the soil"])
    assert "read by OCR from an image" in found.output
    bad = runner.invoke(app, ["ocr", edition, "--pages", "two"])
    assert bad.exit_code == 1 and "not a page list" in bad.output
