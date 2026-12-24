"""Citations that survive a new edition, and fail loudly instead of drifting."""

import sqlite3

import pytest

from lifelong import anchors

QUOTE = "Use ROW_NUMBER() to assign one position to each row."


@pytest.fixture
def two_editions(lib, edition_a, edition_b):
    a = lib.add_file(edition_a, label="A")
    b = lib.add_file(edition_b, work_id=a.work_id, label="B")
    return a, b


def test_pin_and_open(lib, edition_a):
    a = lib.add_file(edition_a, label="A")
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    found = anchors.resolve(lib.conn, anchor_id)
    assert found.status == "ok"
    assert found.quote == QUOTE
    assert found.file_page == 2
    assert found.is_current_edition is True
    assert found.prefix.endswith("visible.\n")


def test_old_citation_survives_new_edition(lib, two_editions):
    """The lesson moved from page 2 (A) to page 3 (B). A's citation must still say page 2."""
    a, b = two_editions
    old = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    new = anchors.pin(lib.conn, b.edition_id, 3, QUOTE)

    found_old = anchors.resolve(lib.conn, old)
    assert found_old.status == "ok"
    assert (found_old.edition_label, found_old.file_page) == ("A", 2)
    assert found_old.is_current_edition is False

    found_new = anchors.resolve(lib.conn, new)
    assert (found_new.edition_label, found_new.file_page) == ("B", 3)
    assert found_new.is_current_edition is True


def test_quote_on_wrong_page_is_refused(lib, two_editions):
    _, b = two_editions
    with pytest.raises(anchors.QuoteError, match="not on file page 2"):
        anchors.pin(lib.conn, b.edition_id, 2, QUOTE)


def test_ambiguous_quote_is_refused(lib, edition_a):
    a = lib.add_file(edition_a)
    with pytest.raises(anchors.QuoteError, match=r"appears \d+ times"):
        anchors.pin(lib.conn, a.edition_id, 3, "e")  # far too short to be unique
    with pytest.raises(anchors.QuoteError, match="empty"):
        anchors.pin(lib.conn, a.edition_id, 2, "   ")


def test_missing_page_is_refused(lib, edition_a):
    a = lib.add_file(edition_a)
    with pytest.raises(anchors.QuoteError, match="no page 9"):
        anchors.pin(lib.conn, a.edition_id, 9, QUOTE)


def test_database_refuses_an_anchor_that_does_not_match(lib, edition_a):
    a = lib.add_file(edition_a)
    block_id = lib.conn.execute(
        "SELECT b.id FROM block b JOIN rendition r ON r.id = b.rendition_id"
        " WHERE r.edition_id = ? AND b.file_page = 2",
        (a.edition_id,),
    ).fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        lib.conn.execute(
            "INSERT INTO anchor (id, block_id, start_cp, end_cp, quote, prefix, suffix,"
            " created_at) VALUES ('anc_x', ?, 0, 5, 'WRONG', '', '', 'now')",
            (block_id,),
        )


def test_history_cannot_be_edited(lib, edition_a):
    a = lib.add_file(edition_a)
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE block SET text = 'rewritten'")
    with pytest.raises(sqlite3.IntegrityError, match="permanent"):
        lib.conn.execute("DELETE FROM block")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE anchor SET quote = 'x' WHERE id = ?", (anchor_id,))


def test_deleted_source_makes_citation_unavailable(lib, two_editions):
    a, _ = two_editions
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    lib.delete_work(a.work_id)
    found = anchors.resolve(lib.conn, anchor_id)
    assert found.status == "unavailable"
    assert found.quote is None  # nothing from a deleted source leaks out


def test_unknown_anchor_is_unavailable(lib):
    assert anchors.resolve(lib.conn, "anc_missing").status == "unavailable"


@pytest.fixture
def tabbed_book(lib, tmp_path, monkeypatch):
    """A book whose PDF extracts with a tab between every word, as some real books do."""
    from lifelong import archive
    from lifelong.parsers import ParsedBlock, ParseResult

    page = (
        "Let\tme\ttell\tyou\tabout\ta\tproblem.\nSave\tmoney\tfirst.\nSave\tmoney\tlater.\n"
        "It won\u2019t take long.\n"
    )

    def parse(_path):
        return ParseResult("fake", "0", {}, [ParsedBlock(1, "page", page, 1)], title="Tabs")

    monkeypatch.setitem(archive.PARSERS, ".txt", ("text/plain", parse))
    source = tmp_path / "tabs.txt"
    source.write_text("any bytes", encoding="utf-8")
    return lib.add_file(source), page


def test_quotes_can_be_typed_with_ordinary_spaces(lib, tabbed_book):
    receipt, page = tabbed_book
    anchor = anchors.pin(lib.conn, receipt.edition_id, 1, "Let me tell you  about a problem.")
    found = anchors.resolve(lib.conn, anchor)
    assert found.status == "ok"
    assert found.quote == "Let\tme\ttell\tyou\tabout\ta\tproblem."  # the page's own characters
    assert page.startswith(found.quote)


def test_flexible_spacing_still_needs_the_same_words(lib, tabbed_book):
    receipt, _ = tabbed_book
    with pytest.raises(anchors.QuoteError, match="not on file page"):
        anchors.pin(lib.conn, receipt.edition_id, 1, "let me tell you about a problem.")  # case
    with pytest.raises(anchors.QuoteError, match="not on file page"):
        anchors.pin(lib.conn, receipt.edition_id, 1, "Let me tell you about a puzzle.")  # a word
    with pytest.raises(anchors.QuoteError, match="2 times"):
        anchors.pin(lib.conn, receipt.edition_id, 1, "Save money")


def test_search_offers_a_quote_with_plain_spaces(lib, tabbed_book):
    from lifelong import search as searching

    receipt, _ = tabbed_book
    hit = searching.search(lib.conn, "problem")[0]
    assert hit.quote == "Let me tell you about a problem."
    assert (
        anchors.resolve(lib.conn, anchors.pin(lib.conn, receipt.edition_id, 1, hit.quote)).status
        == "ok"
    )


def test_straight_and_curly_quotes_match(lib, tabbed_book):
    from lifelong import search as searching

    receipt, _ = tabbed_book
    anchor = anchors.pin(lib.conn, receipt.edition_id, 1, "It won't take long.")
    assert anchors.resolve(lib.conn, anchor).quote == "It won\u2019t take long."
    assert searching.search(lib.conn, "won't")[0].exact
