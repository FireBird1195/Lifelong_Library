"""Titles, authors and publication years: who says so, and how old a source is (T1, T2)."""

import sqlite3
from datetime import UTC, datetime

import pytest
from fpdf import FPDF
from typer.testing import CliRunner

from lifelong import catalogue
from lifelong import db as dbmod
from lifelong import search as searching
from lifelong.catalogue import Dates, FactError, guess_years
from lifelong.cli import app
from lifelong.parsers import ParsedBlock


def pages(*texts: str) -> list[ParsedBlock]:
    return [ParsedBlock(seq=i, kind="page", text=t, file_page=i + 1) for i, t in enumerate(texts)]


def book(tmp_path, *texts: str, name: str = "a-book.pdf", title: str | None = None):
    """A small invented PDF, one page per text."""
    pdf = FPDF(format=(148, 210))
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=UTC))
    if title:
        pdf.set_title(title)
    pdf.set_font("Helvetica", size=11)
    for text in texts:
        pdf.add_page()
        pdf.multi_cell(0, 6, text)
    path = tmp_path / name
    pdf.output(str(path))
    return path


COPYRIGHT_PAGE = "Copyright (c) 1997, 2011 by An Invented Author.\nAll rights reserved."
BODY = "Pay yourself first. In 1929 the market crashed, and it recovered by 1954."


# ---- guessing years ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Copyright © 1997, 2011 by Someone", ("1997", "2011")),
        ("Copyright © 2011. Protected by the Copyright Act of 1976.", (None, "2011")),
        ("First published in 2020. Copyright, Designs and Patents Act 1988.", ("2020", "2020")),
        ("First\tpublished 2001\n© 2005 Some Press", ("2001", "2005")),
        ("© 1999\u20132003 A Press", ("1999", "2003")),
        ("No years here at all.", (None, None)),
    ],
)
def test_years_come_only_from_copyright_and_first_published_lines(text, expected):
    assert guess_years(pages(text)) == expected


def test_years_in_the_body_of_the_book_are_ignored():
    body = ["In 1929 the market crashed. By 1954 it had recovered."] * 30
    middle_copyright = pages(*body[:15], "Copyright © 1950", *body[15:])
    assert guess_years(pages(*body)) == (None, None)
    assert guess_years(middle_copyright) == (None, None)  # deep inside, not front or back


def test_future_years_are_not_believed():
    assert guess_years(pages("Copyright © 2011, 2999")) == (None, "2011")


# ---- showing a source's age (T2) ----------------------------------------------------------


@pytest.mark.parametrize(
    "dates, label",
    [
        (Dates(first="1997", edition="2011", guessed=False), "1997, 29 years ago"),
        (Dates(first=None, edition="2020-09", guessed=True), "2020?"),
        (Dates(first="2018-03-01", edition=None, guessed=False), "2018"),
        (Dates(first="2016", edition=None, guessed=True), "2016?, 10 years ago"),
        (Dates(first=None, edition=None, guessed=False), ""),
    ],
)
def test_labels_say_the_year_and_the_age_of_older_sources(dates, label):
    assert dates.label(now_year=2026) == label


# ---- recording facts --------------------------------------------------------------------


@pytest.fixture
def added(lib, edition_a):
    receipt = lib.add_file(edition_a)
    return lib, receipt.work_id, receipt.edition_id


@pytest.mark.parametrize(
    "field, value, edition, message",
    [
        ("colour", "blue", False, "unknown field"),
        ("first_published", "nineteen ninety", False, "must look like 1997"),
        ("first_published", "97", False, "must look like 1997"),
        ("edition_published", "2011", False, "about an edition"),
        ("first_published", "2011", True, "about a work"),
        ("title", "   ", False, "cannot be empty"),
    ],
)
def test_malformed_facts_are_refused(added, field, value, edition, message):
    lib, work, ed = added
    with pytest.raises(FactError, match=message):
        catalogue.record(lib.conn, work, field, value, edition_id=ed if edition else None)


def test_facts_must_point_at_a_real_work_and_its_own_edition(added, edition_b):
    lib, work, _ = added
    with pytest.raises(FactError, match="no work"):
        catalogue.record(lib.conn, "wrk_missing", "title", "X")
    other = lib.add_file(edition_b)
    assert other.work_id != work
    with pytest.raises(FactError, match="not an edition of"):
        catalogue.record(lib.conn, work, "edition_published", "2001", edition_id=other.edition_id)


def test_your_word_beats_the_file_which_beats_a_guess_and_history_is_kept(added):
    lib, work, _ = added
    catalogue.record(lib.conn, work, "author", "Guessed Name", source="guess")
    catalogue.record(lib.conn, work, "author", "File Name", source="file")
    catalogue.record(lib.conn, work, "author", "Later Guess", source="guess")
    assert catalogue.current(lib.conn, work)["author"].value == "File Name"
    catalogue.set_facts(lib.conn, work, author="  Your   Name ")
    catalogue.record(lib.conn, work, "author", "Another File Name", source="file")
    best = catalogue.current(lib.conn, work)["author"]
    assert (best.value, best.source) == ("Your Name", "owner")
    row = lib.conn.execute("SELECT author FROM work WHERE id = ?", (work,)).fetchone()
    assert row[0] == "Your Name"  # the quick-read column follows the winner
    authors = [f.value for f in catalogue.history(lib.conn, work) if f.field == "author"]
    assert authors[-5:] == [
        "Guessed Name",
        "File Name",
        "Later Guess",
        "Your Name",
        "Another File Name",
    ]


def test_set_facts_is_all_or_nothing(added):
    lib, work, _ = added
    before = len(catalogue.history(lib.conn, work))
    with pytest.raises(FactError):
        catalogue.set_facts(lib.conn, work, title="Fine Title", first_published="soon")
    assert len(catalogue.history(lib.conn, work)) == before


def test_facts_cannot_be_edited_or_deleted(added):
    lib, work, _ = added
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE work_fact SET value = 'x' WHERE work_id = ?", (work,))
    with pytest.raises(sqlite3.IntegrityError, match="permanent"):
        lib.conn.execute("DELETE FROM work_fact WHERE work_id = ?", (work,))


def test_the_database_refuses_a_badly_shaped_year_even_without_the_app(added):
    lib, work, _ = added
    with pytest.raises(sqlite3.IntegrityError):
        lib.conn.execute(
            "INSERT INTO work_fact (work_id, field, value, source, recorded_at)"
            " VALUES (?, 'first_published', '97ish', 'owner', '2026-01-01T00:00:00Z')",
            (work,),
        )


# ---- facts recorded on import (T1) --------------------------------------------------------


def test_import_records_where_each_fact_came_from(lib, tmp_path):
    path = book(tmp_path, COPYRIGHT_PAGE, BODY, name="pay-yourself-first.pdf")
    receipt = lib.add_file(path)
    facts = catalogue.current(lib.conn, receipt.work_id, receipt.edition_id)
    assert (facts["title"].value, facts["title"].source) == ("pay-yourself-first", "guess")
    assert (facts["first_published"].value, facts["first_published"].source) == ("1997", "guess")
    assert facts["edition_published"].value == "2011"
    assert "author" not in facts

    titled = lib.add_file(book(tmp_path, BODY, name="other.pdf", title="An Invented Title"))
    assert catalogue.current(lib.conn, titled.work_id)["title"].source == "file"
    assert catalogue.dates(lib.conn, titled.work_id, titled.edition_id).year is None

    yours = lib.add_file(book(tmp_path, BODY, "page two", name="third.pdf"), title="Mine")
    assert catalogue.current(lib.conn, yours.work_id)["title"].source == "owner"


def test_a_new_edition_keeps_your_facts_and_gets_its_own_year(lib, tmp_path):
    first = lib.add_file(book(tmp_path, "Copyright © 1997", BODY, name="v1.pdf"))
    catalogue.set_facts(lib.conn, first.work_id, title="Pay Yourself First", first_published="1997")
    second = lib.add_file(
        book(tmp_path, "Copyright © 1997, 2017", BODY, "new chapter", name="v2.pdf"),
        work_id=first.work_id,
    )
    now = catalogue.current(lib.conn, first.work_id, second.edition_id)
    assert now["title"].value == "Pay Yourself First"
    assert now["first_published"].source == "owner"
    assert now["edition_published"].value == "2017"
    old = catalogue.current(lib.conn, first.work_id, first.edition_id)
    assert old["edition_published"].value == "1997"


def test_search_results_show_how_old_their_source_is(lib, tmp_path):
    receipt = lib.add_file(book(tmp_path, COPYRIGHT_PAGE, BODY, name="old-advice.pdf"))
    hit = searching.search(lib.conn, "pay yourself first")[0]
    assert hit.dates.year == "1997" and hit.dates.guessed
    assert hit.source.startswith("old-advice (1997?, ")
    catalogue.set_facts(lib.conn, receipt.work_id, title="Old Advice", first_published="1997")
    hit = searching.search(lib.conn, "pay yourself first")[0]
    assert not hit.dates.guessed
    assert hit.source.startswith("Old Advice (1997, ") and "years ago" in hit.source


def test_libraries_from_before_the_catalogue_keep_their_titles(tmp_path, monkeypatch):
    every = dbmod._migration_files()
    monkeypatch.setattr(dbmod, "_migration_files", lambda: [m for m in every if m[0] < 6])
    conn = dbmod.connect(tmp_path / "old.db")
    conn.execute(
        "INSERT INTO work (id, title, author, created_at) VALUES"
        " ('wrk_a', 'Old Title', 'Old Author', '2025-01-01T00:00:00Z'),"
        " ('wrk_b', 'No Author', NULL, '2025-01-02T00:00:00Z')"
    )
    monkeypatch.setattr(dbmod, "_migration_files", lambda: every)
    assert dbmod.migrate(conn) == [m[1] for m in every if m[0] >= 6]
    a, b = catalogue.current(conn, "wrk_a"), catalogue.current(conn, "wrk_b")
    assert (a["title"].value, a["author"].value, a["title"].source) == (
        "Old Title",
        "Old Author",
        "file",
    )
    assert "author" not in b and b["title"].recorded_at == "2025-01-02T00:00:00Z"
    conn.close()


# ---- the command line ---------------------------------------------------------------------


def run(runner, *args, ok=True):
    result = runner.invoke(app, list(args))
    assert (result.exit_code == 0) == ok, result.output
    return result.output.strip()


def test_set_and_facts_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    path = book(tmp_path, COPYRIGHT_PAGE, BODY, name="pay-yourself-first.pdf")
    run(runner, "init")
    run(runner, "add", str(path))
    work = run(runner, "works").split()[0]
    shown = run(runner, "facts", work)
    assert "first_published    1997  (from a guess; confirm or correct it)" in shown
    assert f'lib set {work} --title "pay-yourself-first" --published "1997"' in shown
    assert "--edition-published" in shown and "--edition ed_" in shown

    run(runner, "set", work, "--published", "1997", "--title", "Pay Yourself First")
    shown = run(runner, "facts", work)
    assert "title              Pay Yourself First  (from you)" in shown
    assert "title = pay-yourself-first  (guess)" in shown  # the old value stays in history
    assert "Pay Yourself First" in run(runner, "works")
    assert "(1997, " in run(runner, "search", "pay yourself first")

    assert "must look like 1997" in run(runner, "set", work, "--published", "soon", ok=False)
    assert "needs --edition" in run(runner, "set", work, "--edition-published", "2011", ok=False)
    assert "no work" in run(runner, "facts", "wrk_missing", ok=False)
