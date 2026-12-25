"""Keyword search: token search for recall, a literal check for exact spellings."""

import pytest

from lifelong import anchors
from lifelong import search as searching

QUOTE = "Use ROW_NUMBER() to assign one position to each row."


@pytest.fixture
def two_editions(lib, edition_a, edition_b):
    a = lib.add_file(edition_a, title="Window functions", label="A")
    b = lib.add_file(edition_b, work_id=a.work_id, label="B")
    return a, b


def test_chunks_cover_the_page_with_exact_offsets():
    text = "".join(f"line {i:02d} " + "x" * 50 + "\n" for i in range(30))
    passages = searching.chunk(text, target=200)
    assert len(passages) > 1
    assert passages[0].start == 0
    assert passages[-1].end == len(text)
    for p in passages:
        assert text[p.start : p.end] == p.text  # offsets point back into the page exactly
        assert len(p.text) <= 200
    for before, after in zip(passages, passages[1:], strict=False):
        assert after.start < before.end  # one shared line, so no phrase falls in a gap
        assert after.start > before.start  # and always moving forward


def test_one_very_long_line_still_makes_progress():
    passages = searching.chunk("y" * 5000 + "\nshort\n", target=100)
    assert [len(p.text) for p in passages] == [5001, 6]


def test_the_row_number_trap(lib, two_editions):
    """Token search alone can't tell ROW_NUMBER() from 'ROW NUMBER'; the literal check can."""
    hits = searching.search(lib.conn, "ROW_NUMBER()")
    assert hits[0].exact is True
    assert "ROW_NUMBER()" in hits[0].snippet
    assert (hits[0].edition_label, hits[0].file_page) == ("B", 3)  # the current edition
    words_only = [h for h in hits if not h.exact]
    assert any("ROW NUMBER" in h.snippet for h in words_only)
    assert [h.file_page for h in searching.search(lib.conn, "ROW_NUMBER()", exact_only=True)] == [3]


def test_hits_can_become_citations(lib, two_editions):
    hit = searching.search(lib.conn, "assign one position")[0]
    assert hit.quote == QUOTE
    anchor_id = anchors.pin(lib.conn, hit.edition_id, hit.file_page, hit.quote)
    assert anchors.resolve(lib.conn, anchor_id).status == "ok"


def test_exact_match_across_a_line_break(lib, two_editions):
    hits = searching.search(lib.conn, "rows visible. Use ROW_NUMBER()", exact_only=True)
    assert len(hits) == 1


def test_only_the_current_edition_is_searched(lib, two_editions):
    hits = searching.search(lib.conn, "New foreword")
    assert [(h.edition_label, h.file_page) for h in hits] == [("B", 2)]
    assert all(h.edition_label == "B" for h in searching.search(lib.conn, "window"))


def test_query_syntax_is_never_interpreted(lib, two_editions):
    for query in ['ROW_NUMBER() OR "', "NEAR(row number)", "row*", "text: row", "-row ^number"]:
        searching.search(lib.conn, query)  # must not raise an FTS5 syntax error
    with pytest.raises(searching.SearchError):
        searching.search(lib.conn, "() ...")


def test_index_follows_the_archive(lib, two_editions, blank_page_pdf):
    a, _ = two_editions
    assert searching.sync(lib.conn)["added"] == 1  # the work's current edition
    assert searching.sync(lib.conn)["added"] == 0  # nothing changed, nothing to do
    lib.add_file(blank_page_pdf, title="Other")
    assert searching.sync(lib.conn)["added"] == 1
    lib.delete_work(a.work_id)
    assert searching.sync(lib.conn)["dropped"] == 1
    assert all(h.title == "Other" for h in searching.search(lib.conn, "window"))


def test_rebuild_gives_the_same_answers(lib, two_editions):
    before = [(h.file_page, h.exact, h.snippet) for h in searching.search(lib.conn, "row")]
    stats = searching.rebuild(lib.conn)
    assert stats["added"] == 1 and stats["passages"] > 0
    after = [(h.file_page, h.exact, h.snippet) for h in searching.search(lib.conn, "row")]
    assert before == after


def _page(lib, text: str) -> None:
    """Put one page of text straight into the archive (no PDF needed)."""
    c = lib.conn
    c.execute("INSERT INTO blob VALUES ('" + "a" * 64 + "', 1, 'text/plain', 'x')")
    c.execute("INSERT INTO work (id, title, kind, created_at) VALUES ('wrk_t', 'T', 'book', 'x')")
    c.execute(
        "INSERT INTO edition (id, work_id, blob_sha256, recorded_at)"
        " VALUES ('ed_t', 'wrk_t', '" + "a" * 64 + "', 'x')"
    )
    c.execute(
        "INSERT INTO rendition (id, edition_id, parser, parser_version, options_json,"
        " output_sha256, report_json, created_at) VALUES ('rnd_t', 'ed_t', 't', '1', '{}',"
        " '" + "b" * 64 + "', '{}', 'x')"
    )
    c.execute(
        "INSERT INTO block (rendition_id, seq, kind, text, file_page)"
        " VALUES ('rnd_t', 1, 'page', ?, 1)",
        (text,),
    )
    c.execute("INSERT INTO active_rendition VALUES ('wrk_t', 'ed_t', 'rnd_t', 'x')")


def test_case_and_accents_are_ignored(lib):
    _page(lib, "Le Café de la Société\nNaïve Bayes in Hindi: नमस्ते दुनिया\n")
    assert searching.search(lib.conn, "cafe societe")[0].exact is False  # words match
    assert searching.search(lib.conn, "CAFÉ de la")[0].exact is True  # spelling matches
    assert searching.search(lib.conn, "naive")[0].file_page == 1
    hindi = searching.search(lib.conn, "नमस्ते")
    assert hindi and hindi[0].exact


# ---- passages point into their page (migration 0011) ---------------------------------------


def test_passages_store_no_copy_of_the_text_and_read_it_back_exactly(lib, add_pages):
    tricky = "\n".join(
        [
            "Café crème before the null\x00character and after it.",
            "Emoji 😀 and a combining accent: e\u0301 then ragout.",
            "Tabs\tand    spaces stay as they were.",
        ]
        + [f"line {i} " + "word " * 12 for i in range(20)]
    )
    add_pages(lib, "tricky", tricky)
    searching.sync(lib.conn)
    columns = [r[1] for r in lib.conn.execute("PRAGMA table_info(passage_span)")]
    assert "text" not in columns  # the page text is stored once, in its block
    rows = lib.conn.execute(
        "SELECT p.start_cp, p.end_cp, p.text, b.text FROM passage p"
        " JOIN block b ON b.id = p.block_id"
    ).fetchall()
    assert len(rows) > 1
    for start, end, text, page in rows:
        assert text == page[start:end]  # byte positions survive NUL, emoji and accents
    assert searching.search(lib.conn, "character")  # a word after the NUL is found
    assert searching.search(lib.conn, "ragout")[0].exact


def test_dropping_a_rendition_leaves_the_full_text_index_consistent(lib, two_editions):
    a, b = two_editions
    searching.sync(lib.conn)
    lib.delete_work(a.work_id, "test")  # both editions leave the index
    searching.sync(lib.conn)
    assert lib.conn.execute("SELECT count(*) FROM passage_span").fetchone()[0] == 0
    # FTS5 removes words using the text it was given; if the view returned different
    # text, this check would fail.
    lib.conn.execute("INSERT INTO passage_fts (passage_fts, rank) VALUES ('integrity-check', 1)")
    assert not searching.search(lib.conn, "ROW_NUMBER()")
