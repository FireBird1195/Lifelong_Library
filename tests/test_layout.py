"""Tables and figures as blocks you can search and cite (edge cases G1, G2, G5).

Most tests replace Docling with what it returns for ``fixtures/tables-and-figures.pdf``
(an invented two-page book: a ruled table, a table without lines, and a bar chart), so
they run everywhere. The last tests run Docling itself where it is installed
(``uv sync --extra layout``); CI leaves that extra out because it is about 2 GB.
"""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lifelong import anchors, layout, regions
from lifelong import search as searching
from lifelong.cli import app

PDF = Path(__file__).parent / "fixtures" / "tables-and-figures.pdf"
HARVEST = [
    ["Crop", "2009", "2012", "2015"],
    ["Rye", "4,204", "8,825", "9,961"],
    ["Barley", "1,718", "1,308", "5,509"],
    ["Teff", "2,507", "7,835", "6,140"],
]
RAIN = [
    ["Valley", "Spring", "Autumn"],
    ["Ashdown", "112", "87"],
    ["Merrow", "64", "131"],
    ["Pelling", "98", "45"],
]
CAPTION_1 = "Table 1. Harvest in tonnes by crop and year"
CAPTION_2 = "Table 2. Rain in millimetres by valley and season"
FIGURE = "Figure 1. Water used per hectare, by crop"


def table(caption, rows, y0):
    return {
        "kind": "table",
        "region": {"x0": 130.0, "y0": y0, "x1": 290.0, "y1": y0 + 70},
        "text": regions.table_text(caption, rows),
        "detail": {
            "label": regions.label_of(caption),
            "caption": caption,
            "cells": rows,
            "header_rows": 1,
        },
    }


FOUND = {
    1: [table(CAPTION_1, HARVEST, 193.0)],
    2: [
        table(CAPTION_2, RAIN, 94.0),
        {
            "kind": "figure",
            "region": {"x0": 90.0, "y0": 196.0, "x1": 329.0, "y1": 327.0},
            "text": FIGURE + "\nIn the figure: Barley, Teff, Spelt, Oats",
            "detail": {"label": "Figure 1", "caption": FIGURE},
        },
    ],
}


@pytest.fixture
def fake_docling(monkeypatch):
    monkeypatch.setattr(layout, "engine_name", lambda: "docling (test double)")
    monkeypatch.setattr(layout, "read", lambda path, progress=None: FOUND)


@pytest.fixture
def laid_out(lib, fake_docling):
    receipt = lib.add_file(PDF)
    result = layout.layout_edition(lib, receipt.edition_id)
    return receipt, result


def test_labels_come_from_captions():
    assert regions.label_of("Table 3. Harvest by year") == "Table 3"
    assert regions.label_of("Fig. 2.1: Water") == "Figure 2.1"
    assert regions.label_of("Harvest by year") is None


def test_a_cell_is_named_by_its_row_and_column():
    detail = FOUND[1][0]["detail"]
    text = FOUND[1][0]["text"]
    assert regions.cell_at(detail, text, text.index("8,825")) == ("Rye", "2012")
    assert regions.cell_at(detail, text, text.index("6,140")) == ("Teff", "2015")
    assert regions.cell_at(detail, text, text.index("Harvest")) is None  # the caption
    assert regions.cell_at(detail, text, text.index("2009")) is None  # a header


def test_a_question_naming_a_row_and_a_column_gets_their_value():
    detail = FOUND[1][0]["detail"]
    assert regions.lookup(detail, ["rye", "2012"]) == ("Rye", "2012", "8,825")
    assert regions.lookup(detail, ["barley", "2015"]) == ("Barley", "2015", "5,509")
    assert regions.lookup(detail, ["rye"]) is None  # which year? no confident number
    assert regions.lookup(detail, ["oats", "2012"]) is None  # not in the table


def test_a_table_over_a_page_break_keeps_its_headers_on_the_next_page():
    found = {
        1: [table(CAPTION_1, HARVEST[:3], 400.0)],
        2: [
            {
                "kind": "table",
                "region": {"x0": 130.0, "y0": 60.0, "x1": 290.0, "y1": 90.0},
                "text": "Teff | 2,507 | 7,835 | 6,140",
                "detail": {"label": None, "caption": "", "cells": [HARVEST[3]], "header_rows": 0},
            }
        ],
    }
    layout.join_continued_tables(found)
    rest = found[2][0]["detail"]
    assert rest["label"] == "Table 1" and rest["caption"] == CAPTION_1 + " (continued)"
    assert regions.lookup(rest, ["teff", "2012"]) == ("Teff", "2012", "7,835")


def test_tables_and_figures_become_blocks_after_their_page(lib, laid_out):
    receipt, result = laid_out
    assert (result["tables"], result["figures"]) == (2, 1)
    rows = lib.conn.execute(
        "SELECT seq, kind, file_page, region, detail FROM block WHERE rendition_id = ?"
        " ORDER BY seq",
        (result["rendition_id"],),
    ).fetchall()
    assert [(r["kind"], r["file_page"]) for r in rows] == [
        ("page", 1),
        ("table", 1),
        ("page", 2),
        ("table", 2),
        ("figure", 2),
    ]
    assert json.loads(rows[1]["detail"])["cells"] == HARVEST
    assert json.loads(rows[4]["region"])["y0"] == 196.0


def test_the_page_text_and_earlier_renditions_are_untouched(lib, laid_out):
    receipt, result = laid_out
    before = lib.conn.execute(
        "SELECT text FROM block WHERE rendition_id = ? ORDER BY seq", (receipt.rendition_id,)
    ).fetchall()
    after = lib.conn.execute(
        "SELECT text FROM block WHERE rendition_id = ? AND kind = 'page' ORDER BY seq",
        (result["rendition_id"],),
    ).fetchall()
    assert [r[0] for r in before] == [r[0] for r in after]
    assert (
        lib.conn.execute(
            "SELECT rendition_id FROM active_rendition WHERE edition_id = ?", (receipt.edition_id,)
        ).fetchone()[0]
        == result["rendition_id"]
    )


def test_a_number_is_found_with_its_row_and_column(lib, laid_out):
    hits = searching.search(lib.conn, "8,825")
    in_table = [h for h in hits if h.block_kind == "table"]
    assert in_table and in_table[0].cell == ("Rye", "2012")
    assert in_table[0].location == "Table 1 on file page 1"


def test_a_question_is_answered_from_the_right_row_and_column(lib, laid_out):
    hit = searching.search(lib.conn, "how much rye was harvested in 2012?")[0]
    assert hit.block_kind == "table" and (hit.cell, hit.value) == (("Rye", "2012"), "8,825")
    hit = searching.search(lib.conn, "autumn rain in Merrow")[0]
    assert (hit.cell, hit.value) == (("Merrow", "Autumn"), "131")


def test_a_figure_is_found_by_its_caption(lib, laid_out):
    hits = searching.search(lib.conn, "water used per hectare")
    assert hits[0].block_kind == "figure" and hits[0].what == "Figure 1"


def test_a_row_of_a_table_can_be_pinned_and_reopened(lib, laid_out):
    receipt, _ = laid_out
    anchor = anchors.pin(lib.conn, receipt.edition_id, 2, "Merrow | 64 | 131")
    found = anchors.resolve(lib.conn, anchor)
    assert found.status == "ok" and found.location == "Table 2 on file page 2"


def test_a_quote_on_the_page_itself_still_pins_to_the_page(lib, laid_out):
    receipt, _ = laid_out
    anchor = anchors.pin(lib.conn, receipt.edition_id, 1, "careful records")
    assert anchors.resolve(lib.conn, anchor).block_kind == "page"


def test_running_again_changes_nothing(lib, laid_out):
    receipt, _ = laid_out
    again = layout.layout_edition(lib, receipt.edition_id)
    assert again["already"] and again["rendition_id"] is None
    assert (again["tables"], again["figures"]) == (2, 1)


def test_a_newer_engine_replaces_the_tables_instead_of_doubling_them(lib, laid_out, monkeypatch):
    receipt, _ = laid_out
    monkeypatch.setattr(layout, "engine_name", lambda: "docling (a newer test double)")
    again = layout.layout_edition(lib, receipt.edition_id)
    assert (again["tables"], again["figures"]) == (2, 1)
    assert (
        lib.conn.execute(
            "SELECT count(*) FROM block WHERE rendition_id = ? AND kind = 'table'",
            (again["rendition_id"],),
        ).fetchone()[0]
        == 2
    )


def test_nothing_found_writes_nothing(lib, monkeypatch):
    monkeypatch.setattr(layout, "engine_name", lambda: "docling (test double)")
    monkeypatch.setattr(layout, "read", lambda path, progress=None: {})
    receipt = lib.add_file(PDF)
    assert layout.layout_edition(lib, receipt.edition_id)["rendition_id"] is None
    assert lib.conn.execute("SELECT count(*) FROM rendition").fetchone()[0] == 1


def test_ocr_after_layout_keeps_the_tables(lib, laid_out, monkeypatch):
    from lifelong import ocr

    receipt, result = laid_out
    monkeypatch.setattr(ocr, "engine_name", lambda: "rapidocr (test double)")
    monkeypatch.setattr(
        ocr,
        "read_pages",
        lambda path, pages, progress=None: {2: ("Words read from a scan " * 3, 0.9)},
    )
    done = ocr.ocr_edition(lib, receipt.edition_id, pages=[2])
    kinds = lib.conn.execute(
        "SELECT kind, text FROM block WHERE rendition_id = ? ORDER BY seq",
        (done["rendition_id"],),
    ).fetchall()
    assert [k[0] for k in kinds] == ["page", "table", "page", "table", "figure"]
    assert kinds[3][1].startswith(CAPTION_2)  # the table kept its own text
    assert (
        lib.conn.execute(
            "SELECT parser FROM rendition WHERE id = ?", (done["rendition_id"],)
        ).fetchone()[0]
        == "pypdf+layout+ocr"
    )


def test_the_layout_command(tmp_path, monkeypatch, fake_docling):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    added = runner.invoke(app, ["add", str(PDF)])
    edition = next(w for w in added.output.split() if w.startswith("ed_")).rstrip(",")
    out = runner.invoke(app, ["layout", edition])
    assert out.exit_code == 0, out.output
    assert "found 2 table(s) and 1 figure(s)" in out.output
    found = runner.invoke(app, ["search", "8,825"])
    assert "in Table 1: row Rye, column 2012" in found.output
    asked = runner.invoke(app, ["search", "rye harvest 2012"])
    assert "in Table 1: Rye, 2012 = 8,825" in asked.output
    page = runner.invoke(app, ["page", edition, "1"])
    assert "careful records" in page.output and "Rye | 4,204" not in page.output


def test_an_e_book_is_refused(lib, tmp_path, fake_docling, add_pages):
    receipt = add_pages(lib, "notes", "just text")
    with pytest.raises(layout.LayoutError, match="not a PDF"):
        layout.layout_edition(lib, receipt.edition_id)


# ---- Docling itself, where it is installed ----------------------------------------------

docling_installed = pytest.mark.skipif(
    not layout.installed(), reason="Docling is not installed (uv sync --extra layout)"
)


@docling_installed
def test_docling_reads_both_tables_and_the_captioned_chart():
    found = layout.read(PDF)
    tables = [i for items in found.values() for i in items if i["kind"] == "table"]
    figures = [i for items in found.values() for i in items if i["kind"] == "figure"]
    assert [t["detail"]["cells"] for t in tables] == [HARVEST, RAIN]
    assert [t["detail"]["label"] for t in tables] == ["Table 1", "Table 2"]
    assert [f["detail"]["caption"] for f in figures] == [FIGURE]
    assert "Oats" in figures[0]["text"]


# ---- the schema change, on an archive made before it ----------------------------------


def test_the_block_rebuild_keeps_every_block_citation_and_rule(tmp_path, monkeypatch, edition_a):
    from lifelong import db
    from lifelong.archive import Library

    every = db._migration_files
    monkeypatch.setattr(db, "_migration_files", lambda: [m for m in every() if m[0] < 10])
    write = Library._write_rendition

    class OldSchema:  # the archive code before 0010 wrote blocks without the new columns
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *args):
            return self.conn.execute(sql, *args)

        def executemany(self, sql, rows):
            sql = sql.replace(", region, detail", "").replace(", ?, ?)", ")")
            return self.conn.executemany(sql, [row[:-2] for row in rows])

    monkeypatch.setattr(
        Library,
        "_write_rendition",
        staticmethod(lambda conn, *a: write(OldSchema(conn), *a)),
    )
    with Library(tmp_path / "home") as old:
        receipt = old.add_file(edition_a)
        page = old.conn.execute(
            "SELECT text FROM block WHERE rendition_id = ? AND file_page = 1",
            (receipt.rendition_id,),
        ).fetchone()[0]
        quote = " ".join(page.split()[:4])
        anchor = anchors.pin(old.conn, receipt.edition_id, 1, quote)
        # The search index points at blocks too (written as the code before 0011 did).
        old.conn.execute(
            "INSERT INTO passage (rendition_id, block_id, start_cp, end_cp, text)"
            " SELECT rendition_id, id, 0, length(text), text FROM block WHERE rendition_id = ?",
            (receipt.rendition_id,),
        )
        old.conn.execute("INSERT INTO passage_fts (passage_fts) VALUES ('rebuild')")
        assert old.conn.execute("SELECT count(*) FROM passage").fetchone()[0] > 0
        before = old.conn.execute("SELECT * FROM block ORDER BY id").fetchall()
    monkeypatch.setattr(db, "_migration_files", every)
    monkeypatch.setattr(Library, "_write_rendition", staticmethod(write))
    with Library(tmp_path / "home") as new:
        after = new.conn.execute(
            "SELECT id, rendition_id, seq, kind, text, file_page, printed_label FROM block"
            " ORDER BY id"
        ).fetchall()
        assert [tuple(r) for r in after] == [tuple(r)[:7] for r in before]
        assert anchors.resolve(new.conn, anchor).status == "ok"
        assert new.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert not new.conn.execute("PRAGMA foreign_key_check").fetchall()
        with pytest.raises(Exception, match="immutable"):
            new.conn.execute("UPDATE block SET text = 'changed' WHERE id = ?", (after[0][0],))
        with pytest.raises(Exception, match="permanent"):
            new.conn.execute("DELETE FROM block WHERE id = ?", (after[0][0],))
        assert searching.search(new.conn, quote)[0].exact


# ---- text that points to a figure, showing it, citing all of it (G2, G3, G4) -----------


def test_mentions_are_read_from_ordinary_sentences():
    text = "As Figure 1 shows, oats need water (see Table 2.1; Fig. 3). The table 4 rows down."
    assert regions.mentioned(text) == ["Figure 1", "Table 2.1", "Figure 3"]


def test_a_page_that_mentions_a_figure_brings_it_along(lib, laid_out):
    hits = searching.search(lib.conn, "oats needed the most water")
    page_one = next(h for h in hits if h.block_kind == "page" and h.file_page == 1)
    assert page_one.mentions == [("Figure 1", 2)]  # the figure is on the next page


def test_only_figures_the_edition_really_has_are_named(lib, laid_out):
    hits = searching.search(lib.conn, "harvest of three crops")
    assert all(what != "Table 9" for h in hits for what, _ in h.mentions)
    assert all(not h.mentions for h in hits if h.block_kind == "table")


def test_a_figure_is_cut_from_its_page(lib, laid_out, tmp_path):
    pytest.importorskip("pypdfium2")
    from PIL import Image

    from lifelong import figures

    receipt, _ = laid_out
    found = figures.find(lib.conn, receipt.edition_id, "figure 1")  # any capitals
    assert (found.kind, found.file_page) == ("figure", 2)
    pdf = lib.blobs.path_for(found.blob_sha256)
    bare = Image.open(figures.crop(pdf, 2, found.region, tmp_path / "bare.png")).size
    box = found.region
    assert bare == (
        round((box["x1"] - box["x0"] + 2 * figures.PAD) * figures.SCALE),
        round((box["y1"] - box["y0"] + 2 * figures.PAD) * figures.SCALE),
    )
    # With its caption, found in the page's own text just below the chart, it is taller.
    found.region = {**box, "y1": 300.0}  # a region that stops short of the caption
    shown = figures.crop(pdf, 2, found.region, tmp_path / "f.png", found.caption)
    assert Image.open(shown).size[1] > (300.0 - box["y0"] + 2 * figures.PAD) * figures.SCALE


def test_asking_for_a_figure_that_is_not_there_lists_what_is(lib, laid_out):
    from lifelong import figures

    receipt, _ = laid_out
    with pytest.raises(figures.FigureError, match="Table 1 \\(page 1\\), Table 2"):
        figures.find(lib.conn, receipt.edition_id, "Figure 7")
    assert figures.find(lib.conn, receipt.edition_id, page=1).label == "Table 1"


def test_a_whole_figure_can_be_cited_and_survives_a_new_reading(lib, laid_out, monkeypatch):
    from lifelong import figures

    receipt, _ = laid_out
    found = figures.find(lib.conn, receipt.edition_id, "Figure 1")
    anchor = anchors.pin_whole(lib.conn, found.block_id)
    monkeypatch.setattr(layout, "engine_name", lambda: "docling (newer test double)")
    layout.layout_edition(lib, receipt.edition_id)  # read again: new blocks
    opened = anchors.resolve(lib.conn, anchor)
    assert opened.status == "ok" and opened.whole and opened.what == "Figure 1"
    assert figures.by_block(lib.conn, opened.block_id).region == found.region  # same place
    with pytest.raises(anchors.QuoteError):
        anchors.pin_whole(lib.conn, lib.conn.execute("SELECT min(id) FROM block").fetchone()[0])


def test_a_cited_value_is_named_by_its_row_and_column(lib, laid_out):
    receipt, _ = laid_out
    on_page = anchors.pin(lib.conn, receipt.edition_id, 1, "8,825")
    assert anchors.resolve(lib.conn, on_page).cell is None  # the page's text has no columns
    anchor = anchors.pin(lib.conn, receipt.edition_id, 1, "8,825", within="table 1")
    assert anchors.resolve(lib.conn, anchor).cell == ("Rye", "2012")
    with pytest.raises(anchors.QuoteError, match="no Table 2 on file page 1"):
        anchors.pin(lib.conn, receipt.edition_id, 1, "8,825", within="Table 2")
    row = anchors.pin(lib.conn, receipt.edition_id, 2, "Merrow | 64 | 131")
    assert anchors.resolve(lib.conn, row).cell is None  # a whole row is not one cell


def test_the_figure_commands(tmp_path, monkeypatch, fake_docling):
    pytest.importorskip("pypdfium2")
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    added = runner.invoke(app, ["add", str(PDF)])
    edition = next(w for w in added.output.split() if w.startswith("ed_")).rstrip(",")
    assert runner.invoke(app, ["layout", edition]).exit_code == 0
    out = runner.invoke(app, ["search", "oats needed the most water"]).output
    assert f'refers to Figure 1 (file page 2): lib figure {edition} "Figure 1"' in out
    value = runner.invoke(app, ["search", "8,825"]).output
    assert f'lib pin {edition} 1 "Rye | 4,204 | 8,825 | 9,961" --in "Table 1"' in value
    shown = runner.invoke(app, ["figure", edition, "Table 1"])
    assert shown.exit_code == 0 and shown.output.strip().endswith(".png")
    assert Path(shown.output.strip().split(": ")[-1]).is_file()
    pinned = runner.invoke(app, ["pin-figure", edition, "Figure 1"]).output.strip()
    opened = runner.invoke(app, ["open", pinned]).output
    assert "the whole Figure 1" in opened and f"lib figure {pinned}" in opened
    assert runner.invoke(app, ["figure", pinned]).exit_code == 0
    missing = runner.invoke(app, ["figure", edition, "Figure 9"])
    assert missing.exit_code == 1 and "Known here" in missing.output
