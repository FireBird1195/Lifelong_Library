"""Keyword search you can check.

Two layers, on purpose:

1. **Token search** (SQLite FTS5 with BM25 ranking) finds passages that contain the words,
   fast, in any order, ignoring case, accents and punctuation.
2. **A literal check** then looks for your exact spelling in each candidate.

Why both? FTS5 splits ``ROW_NUMBER()`` into the words "row" and "number", so token search
alone ranks "Compare ROW NUMBER with the function spelling" as high as the sentence that
really says ``ROW_NUMBER()``. For code, formulas and names, the spelling *is* the meaning.
So every hit says whether your exact text is on the page, and exact hits come first.

The index is disposable: ``sync`` keeps it in step with the archive (only the edition each
work currently uses, only live works), and ``rebuild`` throws it away and starts again.
Every hit maps back to a page block and character offsets, so it can become an anchor.
"""

import re
import sqlite3
from dataclasses import dataclass

from . import anchors, catalogue
from . import db as dbmod
from .clock import utc_now

CHUNKER = "lines-v2"  # v2: also marks copyright and contents pages (see is_front_matter)
TARGET_CHARS = 600  # roughly a paragraph or two
SNIPPET_CHARS = 220
CANDIDATES = 200


@dataclass
class Passage:
    start: int
    end: int
    text: str


@dataclass
class Hit:
    rank: int
    exact: bool
    score: float
    work_id: str
    title: str
    edition_id: str
    edition_label: str | None
    file_page: int | None
    printed_label: str | None
    block_id: int
    snippet: str
    quote: str | None  # a line around the exact match, ready for `lib pin`, if unique on its page
    front_matter: bool = False  # a copyright or contents page: ranked after the real text
    dates: catalogue.Dates | None = None  # when it was written, so old advice shows its age

    @property
    def source(self) -> str:
        """'Title (1997, 29 years ago)', or just the title if the year is unknown."""
        when = self.dates.label() if self.dates else ""
        return f"{self.title} ({when})" if when else self.title

    @property
    def location(self) -> str:
        where = f"file page {self.file_page}"
        if self.printed_label:
            where += f" (printed {self.printed_label})"
        return where


class SearchError(ValueError):
    """The query has nothing searchable in it."""


# ---- cutting pages into passages --------------------------------------------------------


def chunk(text: str, target: int = TARGET_CHARS) -> list[Passage]:
    """Cut a page into passages of whole lines, about ``target`` characters each.

    Consecutive passages share one line, so a phrase that straddles a boundary is still
    found whole in one of them. Offsets are code points into the page text.
    """
    lines, pos = [], 0
    for line in text.splitlines(keepends=True):
        lines.append((pos, pos + len(line)))
        pos += len(line)
    passages: list[Passage] = []
    i = 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and lines[j + 1][1] - lines[i][0] <= target:
            j += 1
        start, end = lines[i][0], lines[j][1]
        body = text[start:end]
        if body.strip():
            passages.append(Passage(start, end, body))
        if j + 1 >= len(lines):
            break
        i = j if j > i else j + 1  # overlap one line, but always move forward
    return passages


# ---- copyright and contents pages ------------------------------------------------------

COPYRIGHT_MARKS = (
    "©",
    "copyright",
    "all rights reserved",
    "isbn",
    "first published",
    "published by",
    "printed in",
    "library of congress",
    "cataloging",
    "cataloguing",
)
CONTENTS_LINE = re.compile(r"(\.{3,}|…|\s{2,}|\t)\s*\d{1,4}\s*$")


def is_front_matter(page: str) -> bool:
    """True for a book's copyright page or a table of contents.

    These pages repeat chapter titles and publisher details, so they match many searches
    without saying anything. They are only ranked lower, never hidden. The rule is
    deliberately narrow: a copyright page needs two different publishing marks, and a
    contents page needs most of its lines to end in a page number.
    """
    lowered = page.lower()
    if sum(mark in lowered for mark in COPYRIGHT_MARKS) >= 2:
        return True
    lines = [line for line in page.splitlines() if line.strip()]
    numbered = sum(bool(CONTENTS_LINE.search(line)) for line in lines)
    return len(lines) >= 5 and numbered >= 0.5 * len(lines)


# ---- keeping the index in step with the archive ----------------------------------------


def _wanted(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT ar.rendition_id FROM active_rendition ar"
        " JOIN live_edition le ON le.id = ar.edition_id"
    ).fetchall()
    return {r[0] for r in rows}


def _indexed(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT rendition_id FROM search_index_state")}


def _drop(conn: sqlite3.Connection, rendition_id: str) -> None:
    conn.execute(
        "INSERT INTO passage_fts (passage_fts, rowid, text)"
        " SELECT 'delete', id, text FROM passage WHERE rendition_id = ?",
        (rendition_id,),
    )
    conn.execute("DELETE FROM passage WHERE rendition_id = ?", (rendition_id,))
    conn.execute("DELETE FROM search_index_state WHERE rendition_id = ?", (rendition_id,))


def _add(conn: sqlite3.Connection, rendition_id: str) -> int:
    count = 0
    blocks = conn.execute(
        "SELECT id, text FROM block WHERE rendition_id = ? ORDER BY seq", (rendition_id,)
    ).fetchall()
    for block in blocks:
        front = int(is_front_matter(block["text"]))
        for p in chunk(block["text"]):
            cur = conn.execute(
                "INSERT INTO passage (rendition_id, block_id, start_cp, end_cp, text,"
                " front_matter) VALUES (?, ?, ?, ?, ?, ?)",
                (rendition_id, block["id"], p.start, p.end, p.text, front),
            )
            conn.execute(
                "INSERT INTO passage_fts (rowid, text) VALUES (?, ?)", (cur.lastrowid, p.text)
            )
            count += 1
    conn.execute(
        "INSERT INTO search_index_state (rendition_id, chunker, passages, indexed_at)"
        " VALUES (?, ?, ?, ?)",
        (rendition_id, CHUNKER, count, utc_now()),
    )
    return count


def sync(conn: sqlite3.Connection) -> dict[str, int]:
    """Index what should be searchable and drop what should not. Cheap when nothing changed."""
    wanted, indexed = _wanted(conn), _indexed(conn)
    stale = {
        r[0]
        for r in conn.execute(
            "SELECT rendition_id FROM search_index_state WHERE chunker != ?", (CHUNKER,)
        )
    }
    to_drop = (indexed - wanted) | (stale & wanted)
    to_add = (wanted - indexed) | (stale & wanted)
    if not to_drop and not to_add:
        return {"added": 0, "dropped": 0, "passages": 0}
    passages = 0
    with dbmod.Transaction(conn):
        for rendition_id in sorted(to_drop):
            _drop(conn, rendition_id)
        for rendition_id in sorted(to_add):
            passages += _add(conn, rendition_id)
    return {"added": len(to_add), "dropped": len(to_drop), "passages": passages}


def rebuild(conn: sqlite3.Connection) -> dict[str, int]:
    """Throw the whole index away and build it again from the archive."""
    with dbmod.Transaction(conn):
        conn.execute("DELETE FROM passage")
        conn.execute("DELETE FROM search_index_state")
        conn.execute("INSERT INTO passage_fts (passage_fts) VALUES ('rebuild')")
    return sync(conn)


# ---- searching --------------------------------------------------------------------------


def fts_query(query: str) -> str:
    """Turn what you typed into a safe FTS5 query: every word must appear, in any order.

    Each space-separated piece becomes a quoted phrase, so FTS5 operators (AND, OR, NEAR,
    *, :, ^, parentheses) in your text are treated as plain words, never as syntax.
    ``ROW_NUMBER()`` becomes the phrase "row number".
    """
    pieces = [p for p in query.split() if re.search(r"\w", p)]
    if not pieces:
        raise SearchError("type at least one word or number to search for")
    return " ".join('"' + p.replace('"', '""') + '"' for p in pieces)


def literal_pattern(query: str) -> re.Pattern[str]:
    """Your exact text, ignoring case, any spacing between words, and curly versus straight
    quotes (see ``anchors.typed_pattern``)."""
    return re.compile(anchors.typed_pattern(query), re.IGNORECASE)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _snippet(text: str, at: int, length: int) -> str:
    half = (SNIPPET_CHARS - length) // 2
    start, end = max(0, at - max(half, 0)), min(len(text), at + length + max(half, 0))
    body = _one_line(text[start:end])
    return ("..." if start > 0 else "") + body + ("..." if end < len(text) else "")


def _quote_for(block_text: str, start: int, end: int) -> str | None:
    """The full line (or lines) around a match, if that text is unique on the page.

    Spacing is shown as plain single spaces, so the quote can be copied and typed:
    ``lib pin`` accepts any spacing (some books extract with tabs between words).
    """
    line_start = block_text.rfind("\n", 0, start) + 1
    line_end = block_text.find("\n", end)
    line = block_text[line_start : len(block_text) if line_end == -1 else line_end]
    for candidate in (_one_line(line), _one_line(block_text[start:end])):
        if candidate and len(anchors.quote_pattern(candidate).findall(block_text)) == 1:
            return candidate
    return None


def search(
    conn: sqlite3.Connection, query: str, *, limit: int = 10, exact_only: bool = False
) -> list[Hit]:
    """Find passages for ``query``. Exact-spelling hits first, then BM25 order."""
    match = fts_query(query)
    sync(conn)
    pattern = literal_pattern(query)
    rows = conn.execute(
        "SELECT p.id, p.block_id, p.start_cp, p.text, p.front_matter, bm25(passage_fts) AS score,"
        " b.text AS block_text, b.file_page, b.printed_label,"
        " e.id AS edition_id, e.label AS edition_label, w.id AS work_id, w.title"
        " FROM passage_fts"
        " JOIN passage p ON p.id = passage_fts.rowid"
        " JOIN block b ON b.id = p.block_id"
        " JOIN rendition r ON r.id = p.rendition_id"
        " JOIN live_edition e ON e.id = r.edition_id"
        " JOIN work w ON w.id = e.work_id"
        " WHERE passage_fts MATCH ?"
        " ORDER BY score LIMIT ?",
        (match, CANDIDATES),
    ).fetchall()

    exact_hits, word_hits, seen = [], [], set()
    first_word = re.search(r"\w+", query).group(0).lower()
    for row in rows:
        found = pattern.search(row["text"])
        if found:
            block_start = row["start_cp"] + found.start()
            key = (row["block_id"], block_start)  # the same match seen through two passages
            at, length = found.start(), found.end() - found.start()
            quote = _quote_for(
                row["block_text"], block_start, block_start + found.end() - found.start()
            )
        else:
            if exact_only:
                continue
            key = (row["block_id"], None)  # one words-only hit per page is enough
            at, length, quote = max(row["text"].lower().find(first_word), 0), len(first_word), None
        if key in seen:
            continue
        seen.add(key)
        hit = Hit(
            rank=0,
            exact=bool(found),
            score=row["score"],
            work_id=row["work_id"],
            title=row["title"],
            edition_id=row["edition_id"],
            edition_label=row["edition_label"],
            file_page=row["file_page"],
            printed_label=row["printed_label"],
            block_id=row["block_id"],
            snippet=_snippet(row["text"], at, length),
            quote=quote,
            front_matter=bool(row["front_matter"]),
        )
        (exact_hits if found else word_hits).append(hit)

    exact_pages = {h.block_id for h in exact_hits}
    word_hits = [h for h in word_hits if h.block_id not in exact_pages]
    # The real text first, then copyright and contents pages; within each, exact spellings
    # before words only; and BM25 order within that (rows arrived in BM25 order, and
    # Python's sort keeps that order for equal keys).
    hits = sorted(exact_hits + word_hits, key=lambda h: h.front_matter)
    known: dict[str, catalogue.Dates] = {}
    for hit in hits[:limit]:
        if hit.edition_id not in known:
            known[hit.edition_id] = catalogue.dates(conn, hit.work_id, hit.edition_id)
        hit.dates = known[hit.edition_id]
    for i, hit in enumerate(hits[:limit], start=1):
        hit.rank = i
    return hits[:limit]
