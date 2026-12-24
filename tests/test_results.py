"""Results you can trust: one page once, the next page's caveat, garbled scans, and who
wrote a journal entry (edge cases C4, F1, F2, N4 in docs/edge-cases.md)."""

from datetime import UTC, datetime

import pytest
from fpdf import FPDF
from typer.testing import CliRunner

from lifelong import journal, quality
from lifelong import search as searching
from lifelong.cli import app

PROSE = (
    "Spend less than you earn and keep the difference somewhere safe. The habit matters "
    "more than the amount, because a habit compounds over decades while a single large "
    "deposit does not. Write the rule down, look at it every month, and change it only "
    "when your life changes. "
)
GARBLED = (
    "Spcnd 1ess tlian y0u earn and k33p the d1fference s0mewhere sa4e. Tbe hab1t rnatters "
    "m0re than the arn0unt, bec4use a hab1t c0mpounds 0ver dec4des wh1le a s1ngle 1arge "
    "dep0sit d0es n0t. Wr1te the ru1e d0wn, 1ook at 1t every rn0nth, and chang3 1t 0nly. "
)


def book(tmp_path, *texts: str, name: str = "book.pdf"):
    pdf = FPDF(format=(148, 210))
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=UTC))
    pdf.set_font("Helvetica", size=10)
    for text in texts:
        pdf.add_page()
        pdf.multi_cell(0, 5, text)
    path = tmp_path / name
    pdf.output(str(path))
    return path


# ---- F2: text that looks garbled ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        PROSE * 2,
        "Year  Revenue  Cost\n" + "\n".join(f"{1990 + i}  {i * 1234}  {i * 77}" for i in range(30)),
        "SELECT name, ROW_NUMBER() OVER (PARTITION BY team ORDER BY score DESC) AS rn\n" * 6,
        "Use HTTP and HTML over TCP; the 2nd and 3rd runs took 10km, 5kg and 1990s mp3 files. " * 4,
        "पैसे बचाना एक आदत है, और आदत समय के साथ बढ़ती है। " * 8,
        "too short to judge: rn0ney y0u",
    ],
    ids=["prose", "table", "code", "acronyms-units", "hindi", "short"],
)
def test_ordinary_text_is_not_flagged(text):
    assert quality.problem(text) is None


@pytest.mark.parametrize(
    "text, reason",
    [
        (GARBLED * 2, "garbled words"),
        (" ".join(" ".join(word) for word in (PROSE * 2).split()), "letters spaced apart"),
        ((PROSE * 2).replace("e", "\ufffd"), "unreadable characters"),
    ],
)
def test_garbled_text_is_flagged_with_a_reason(text, reason):
    assert quality.problem(text) == reason


def test_import_and_search_warn_about_garbled_pages(lib, tmp_path):
    path = book(tmp_path, PROSE * 3, GARBLED * 3, PROSE * 3)
    receipt = lib.add_file(path)
    assert receipt.pages_low_quality == [2]
    assert "text looks garbled on pages 2" in receipt.summary()
    assert lib.add_file(path).pages_low_quality == [2]  # the same file again: still said

    hit = searching.search(lib.conn, "dec4des")[0]
    assert (hit.file_page, hit.low_quality) == (2, "garbled words")
    assert searching.search(lib.conn, "decades")[0].low_quality is None


def test_the_command_line_warns_on_garbled_pages_without_breaking_scripts(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    pages = (PROSE * 3 + "Clean end.", GARBLED * 3 + "Tbe 1ast w0rd.")
    runner.invoke(app, ["add", str(book(tmp_path, *pages))])
    edition = runner.invoke(app, ["works"]).output.split("active edition ")[1].split()[0]
    out = runner.invoke(app, ["search", "dec4des"]).output
    assert "text looks garbled (garbled words): check the page before quoting" in out

    pinned = runner.invoke(app, ["pin", edition, "2", "Tbe 1ast w0rd."])
    assert pinned.exit_code == 0, pinned.output
    assert pinned.stdout.strip().startswith("anc_")  # stdout is still just the ID
    assert "looks garbled" in pinned.stderr
    assert "looks garbled" in runner.invoke(app, ["open", pinned.stdout.strip()]).stderr
    clean = runner.invoke(app, ["pin", edition, "1", "Clean end."])
    assert clean.exit_code == 0 and not clean.stderr

    page = runner.invoke(app, ["page", edition, "2"])
    assert "dep0sit" in page.stdout and "looks garbled" in page.stderr
    assert runner.invoke(app, ["page", edition, "9"]).exit_code == 1


# ---- C4: one page, one result; one edition per work --------------------------------------


def test_a_page_with_many_matches_is_listed_once(lib, tmp_path):
    long_page = (PROSE * 2 + "Pay yourself first.\n") * 4  # four matches, in several passages
    lib.add_file(book(tmp_path, long_page, PROSE * 3))
    hits = searching.search(lib.conn, "pay yourself first")
    assert [h.file_page for h in hits] == [1]
    assert hits[0].matches == 4


def test_two_editions_of_one_work_are_one_voice(lib, tmp_path):
    first = lib.add_file(book(tmp_path, PROSE * 3, name="v1.pdf"))
    second = lib.add_file(
        book(tmp_path, PROSE * 3, "A new chapter.", name="v2.pdf"), work_id=first.work_id
    )
    hits = searching.search(lib.conn, "keep the difference")
    assert {h.edition_id for h in hits} == {second.edition_id}


# ---- F1: the caveat on the next page -----------------------------------------------------

CLAIM = "Always pay off the smallest debt first."
CAVEAT = "Unless a larger debt charges far more interest; then pay that one first."


def test_a_match_near_the_end_of_a_page_shows_how_the_next_page_begins(lib, tmp_path):
    lib.add_file(book(tmp_path, PROSE * 3 + CLAIM, CAVEAT + " " + PROSE, PROSE * 3))
    hit = searching.search(lib.conn, "smallest debt first")[0]
    assert (hit.file_page, hit.next_page) == (1, 2)
    assert hit.next_opening.startswith(CAVEAT)


def test_no_next_page_note_when_the_match_is_mid_page_or_on_the_last_page(lib, tmp_path):
    lib.add_file(book(tmp_path, CLAIM + " " + PROSE * 4, PROSE, PROSE * 2 + "The last word."))
    assert searching.search(lib.conn, "smallest debt first")[0].next_page is None
    assert searching.search(lib.conn, "the last word")[0].next_page is None


def test_search_and_side_by_side_print_the_next_page(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    runner.invoke(app, ["add", str(book(tmp_path, PROSE * 3 + CLAIM, CAVEAT, name="a.pdf"))])
    runner.invoke(app, ["add", str(book(tmp_path, CLAIM + " " + PROSE * 4, name="b.pdf"))])
    out = runner.invoke(app, ["search", "smallest debt first"]).output
    assert out.startswith("2 page(s) from 2 work(s); each page is listed once.")
    assert f"continues on file page 2: {CAVEAT}" in out
    wide = runner.invoke(app, ["search", "smallest debt first", "--side-by-side"]).output
    assert "(continues on file page 2:" in wide


# ---- N4: who wrote a journal entry -------------------------------------------------------


def test_model_written_text_is_never_shown_as_yours(lib, tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(lib.home))
    entry = journal.add(lib.conn, "thought", "A summary drafted by a model", author="model")
    journal.revise(lib.conn, entry, "My own rewording")
    lib.close()
    out = CliRunner().invoke(app, ["show", entry]).output
    assert "by a model, not by you): A summary drafted by a model" in out
    mine = [line for line in out.splitlines() if "My own rewording" in line][0]
    assert "by a model" not in mine


def test_capitals_you_type_rank_their_pages_first(lib, tmp_path):
    """EXPLAIN in a SQL book beats 'explain' in prose; lowercase typing keeps BM25 order."""
    pages = (
        "Explain it plainly to a beginner. Explain it again, and explain it once more.",
        "EXPLAIN shows how the database intends to run a long and complicated query.",
    )
    lib.add_file(book(tmp_path, *pages))
    by_words = searching.search(lib.conn, "explain")
    assert [h.file_page for h in by_words] == [1, 2]  # BM25: three mentions beat one
    assert not any(h.same_case for h in by_words)
    typed = searching.search(lib.conn, "EXPLAIN")
    assert [h.file_page for h in typed] == [2, 1]
    assert typed[0].same_case and all(h.exact for h in typed)
