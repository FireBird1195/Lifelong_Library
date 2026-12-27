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

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field

from . import anchors, catalogue, quality, regions
from . import db as dbmod
from .clock import utc_now
from .parsers import describe_location, unit_name

CHUNKER = "lines-v6"  # v2: copyright, contents; v3: garbled; v4: text hashes; v5: index,
# notes; v6: tables are not contents pages. Vectors are kept by text hash, so a new version
# re-indexes the words only.

TARGET_CHARS = 600  # roughly a paragraph or two
SNIPPET_CHARS = 220
# A match this close to the end of its page may continue on the next one (edge case F1).
CONTINUES_WITHIN = 400
OPENING_CHARS = 200  # how much of the next page to show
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
    matches: int = 1  # how many times your exact text is on this page
    low_quality: str | None = None  # why the page's text looks garbled, if it does
    next_page: int | None = None  # the match is near the end of its page: it may go on here
    next_opening: str | None = None  # the start of that next page
    end_cp: int = 0  # where the match ends in the page text
    meaning_only: bool = False  # found by meaning search; none of your words is here
    similarity: float | None = None  # closeness in meaning, 0 to 1, if meaning search ran
    same_case: bool = False  # the exact match has your capitals too (EXPLAIN, not explain)
    rerank: float | None = None  # the reranker's score, 0 to 1, if it read this page
    weak: bool = False  # close, but not close enough to count: shown only if asked for

    @property
    def source(self) -> str:
        """'Title (1997, 29 years ago)', or just the title if the year is unknown."""
        when = self.dates.label() if self.dates else ""
        return f"{self.title} ({when})" if when else self.title

    block_kind: str = "page"  # "paragraph" for a section of an e-book (no fixed pages)
    what: str | None = None  # "Table 3" or "Figure 2" when the hit is a table or figure
    cell: tuple[str, str] | None = None  # (row, column) headers of a matched table value
    value: str | None = None  # the value where the row and column your query names meet
    # Tables and figures this page points to ("as Figure 3 shows"), with the page each is
    # on, so a figure on the next page comes with the text that explains it (G4).
    mentions: list[tuple[str, int | None]] = field(default_factory=list)

    @property
    def location(self) -> str:
        return describe_location(self.block_kind, self.file_page, self.printed_label, self.what)

    @property
    def next_location(self) -> str:
        """Where ``next_page`` is, in the same words as ``location``."""
        return f"{unit_name(self.block_kind)} {self.next_page}"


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
# An index or endnote line ends in page numbers: "Prado, Angel, 136–38" or "... 1999), 1."
REFERENCE_LINE = re.compile(r"[,\s]\d{1,4}(?:\s*[–-]\s*\d{1,4})?(?:n\d*)?\.?\s*$")
# A table row also ends in numbers, but names its row first: "Barley: 140, 165, 190".
_VALUE = r"\d+(?:[.,]\d+)?%?"
TABLE_ROW = re.compile(rf"^\s*[^\d:]{{1,40}}:\s*{_VALUE}(?:\s*[,;\s]\s*{_VALUE})+\s*$")


def _caption(line: str) -> bool:
    """A table or figure's caption; "Table 4. Seed rates ..... 45" in a list of tables is
    a contents line instead."""
    return bool(regions.LABEL.match(line)) and not (
        CONTENTS_LINE.search(line) or REFERENCE_LINE.search(line)
    )


def is_front_matter(page: str) -> bool:
    """True for a book's copyright page, contents, index or endnotes.

    These pages repeat chapter titles, terms and publisher details, so they match many
    searches without saying anything: an index lists "salary negotiation, 134" and outranks
    the page that teaches it. They are only ranked lower, never hidden. The rule is
    deliberately narrow: a copyright page needs two different publishing marks, and the
    others need most of their lines to end in page numbers. A page with a table caption
    ("Table 4. Seed rate") or rows like "Barley: 140, 165, 190" is a table, not an index:
    `lib ask` leaves front matter out, so a table taken for one is never answered from.
    """
    lowered = page.lower()
    if sum(mark in lowered for mark in COPYRIGHT_MARKS) >= 2:
        return True
    lines = [line for line in page.splitlines() if line.strip()]
    if len(lines) < 5 or any(_caption(line) for line in lines):
        return False
    numbered = sum(bool(CONTENTS_LINE.search(line)) for line in lines)
    referenced = sum(
        bool(REFERENCE_LINE.search(line)) and not TABLE_ROW.search(line) for line in lines
    )
    return max(numbered, referenced) >= 0.5 * len(lines)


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
    conn.execute("DELETE FROM passage_span WHERE rendition_id = ?", (rendition_id,))
    conn.execute("DELETE FROM search_index_state WHERE rendition_id = ?", (rendition_id,))


def _add(conn: sqlite3.Connection, rendition_id: str) -> int:
    count = 0
    blocks = conn.execute(
        "SELECT id, text, file_page FROM block WHERE rendition_id = ? ORDER BY seq",
        (rendition_id,),
    ).fetchall()
    report = conn.execute(
        "SELECT report_json FROM rendition WHERE id = ?", (rendition_id,)
    ).fetchone()
    from_images = quality.ocr_pages(report[0] if report else None)
    for block in blocks:
        front = int(is_front_matter(block["text"]))
        weak = quality.problem(block["text"])
        if block["file_page"] in from_images:
            weak = quality.OCR_REASON + (f", and {weak}" if weak else "")
        text = block["text"]
        for p in chunk(text):
            encoded = p.text.encode("utf-8")
            # The text is not stored twice: the passage view reads it from the block by
            # byte position (migration 0011), so both kinds of position are kept.
            byte_at = len(text[: p.start].encode("utf-8"))
            byte_end = byte_at + len(encoded)
            digest = hashlib.sha256(encoded).hexdigest()
            cur = conn.execute(
                "INSERT INTO passage_span (rendition_id, block_id, start_cp, end_cp,"
                " start_byte, end_byte, front_matter, low_quality, text_sha256)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rendition_id, block["id"], p.start, p.end, byte_at, byte_end, front, weak, digest),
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
        conn.execute("DELETE FROM passage_span")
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


# Words that carry no topic: a question's "how", "should", "my". They still count for
# exact spellings; they are only left out when no passage has every word you typed.
_FILLER_WORDS = """
    a about above after again all also am an and any are as at be because been before
    being below between both but by can could did do does doing down during each few for
    from further had has have having he her here hers herself him himself his how i if in
    into is it its itself just me more most my myself no nor not of off on once only or
    other our ours ourselves out over own same she should so some such than that the their
    theirs them themselves then there these they this those through to too under until up
    very was we were what when where which while who whom why will with would you your
    yours yourself yourselves get got make way ways thing things much many really"""
FILLER = frozenset(_FILLER_WORDS.split())
# Endings removed to match other forms of a word, longest first.
_SUFFIXES = ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ied", "ers", "er",
             "ed", "es", "ly", "s", "e")  # fmt: skip


def topic_words(query: str) -> list[str]:
    """The words of ``query`` that are not filler, lower-cased, each once, in order."""
    words = [w.lower() for w in re.findall(r"\w+", query)]
    return list(dict.fromkeys(w for w in words if w not in FILLER))


def word_stem(word: str) -> str:
    """A crude stem for matching word forms: "negotiating" and "negotiate" share "negotiat".

    It is searched as a prefix, so it finds every word that starts with it. A word that
    would shrink below four letters is kept whole and matched exactly.
    """
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def topic_query(query: str) -> str | None:
    """The FTS5 query for a natural question: every topic word, in any of its forms.

    "how should I negotiate my salary?" becomes ``"negotiat"* "salary"``. Used only when
    no passage has every word you typed. None when nothing is left to search for, or
    when it would be the same search again.
    """
    words = topic_words(query)
    terms = []
    for word in words:
        stem = word_stem(word)
        terms.append('"' + stem.replace('"', '""') + '"' + ("*" if stem != word else ""))
    typed = [w.lower() for w in re.findall(r"\w+", query)]
    if not terms or [t.strip('"') for t in terms] == typed:
        return None
    return " ".join(terms)


def literal_pattern(query: str) -> re.Pattern[str]:
    """Your exact text, ignoring case, any spacing between words, and curly versus straight
    quotes (see ``anchors.typed_pattern``)."""
    return re.compile(anchors.typed_pattern(query), re.IGNORECASE)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _first_word_at(text: str, words: list[str]) -> tuple[int, int]:
    """Where the first of ``words`` appears in ``text`` (for the snippet), and its length."""
    lowered = text.lower()
    found = [(lowered.find(w), len(w)) for w in words if lowered.find(w) >= 0]
    return min(found) if found else (0, len(words[0]))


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


# Read from passage_span, not the passage view: the block's text is fetched anyway, so the
# passage's text is cut from it here (_with_text) instead of a second time inside SQLite.
_PASSAGE_COLUMNS = (
    "p.id, p.block_id, p.start_cp, p.end_cp, p.front_matter, p.low_quality,"
    " b.text AS block_text, b.file_page, b.printed_label, b.kind AS block_kind, b.detail,"
    " e.id AS edition_id, e.label AS edition_label, w.id AS work_id, w.title"
)
_PASSAGE_JOINS = (
    " JOIN block b ON b.id = p.block_id"
    " JOIN rendition r ON r.id = p.rendition_id"
    " JOIN live_edition e ON e.id = r.edition_id"
    " JOIN work w ON w.id = e.work_id"
)


def _with_text(rows) -> list[dict]:
    return [{**dict(r), "text": r["block_text"][r["start_cp"] : r["end_cp"]]} for r in rows]


def _keyword_rows(conn: sqlite3.Connection, match: str) -> list[dict]:
    return _with_text(
        conn.execute(
            f"SELECT {_PASSAGE_COLUMNS}, bm25(passage_fts) AS score"
            " FROM passage_fts JOIN passage_span p ON p.id = passage_fts.rowid"
            f"{_PASSAGE_JOINS}"
            " WHERE passage_fts MATCH ?"
            " ORDER BY score LIMIT ?",
            (match, CANDIDATES),
        )
    )


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 10,
    exact_only: bool = False,
    embedder=None,
    include_weak: bool = False,
) -> list[Hit]:
    """Find passages for ``query``. Exact-spelling hits first, then BM25 order.

    With an ``embedder`` (see meaning.py), passages close in meaning join in, and the
    order below the exact hits comes from fusing both rankings (``_fuse``). An embedder
    with a ``reranker`` also rescues pages just under the closeness cut-off.

    ``include_weak`` adds, after the real results and marked ``weak``, the pages that were
    close but did not count, closest first: what an app can show as "the closest pages"
    when nothing else is found. Answers never use them.
    """
    match = fts_query(query)
    sync(conn)
    pattern = literal_pattern(query)
    # Capitals you typed are a signal (EXPLAIN, NULL, RANK): pages that match them come first.
    cased = re.compile(anchors.typed_pattern(query)) if query != query.lower() else None
    rows = _keyword_rows(conn, match)
    # No passage has every word you typed: try the topic words alone, in any form.
    fallback = None if rows or exact_only else topic_query(query)
    if fallback:
        rows = _keyword_rows(conn, fallback)

    exact_hits, word_hits, seen_exact, seen_words = [], [], set(), set()
    words = [word_stem(w) for w in topic_words(query)] or [re.search(r"\w+", query).group(0)]
    for row in rows:
        # One result per page: its best passage speaks for it, and an exact match anywhere
        # on the page beats words only (word hits on such pages are dropped below).
        found = pattern.search(row["text"])
        seen = seen_exact if found else seen_words
        if row["block_id"] in seen or (exact_only and not found):
            continue
        seen.add(row["block_id"])
        if found:
            block_start = row["start_cp"] + found.start()
            at, length = found.start(), found.end() - found.start()
            quote = _quote_for(row["block_text"], block_start, block_start + length)
            matches = len(pattern.findall(row["block_text"]))
        else:
            at, length = _first_word_at(row["text"], words)
            quote, matches = None, 0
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
            matches=matches,
            low_quality=row["low_quality"],
            block_kind=row["block_kind"],
            end_cp=row["start_cp"] + at + length,
            same_case=bool(found and cased and cased.search(row["block_text"])),
        )
        if row["detail"]:
            _describe_region(hit, row, row["start_cp"] + at if found else None, words)
        (exact_hits if found else word_hits).append(hit)

    exact_pages = {h.block_id for h in exact_hits}
    word_hits = [h for h in word_hits if h.block_id not in exact_pages]
    weak: list[Hit] = []
    if embedder is not None and not exact_only:
        exact_hits, word_hits, weak = _fuse(conn, query, embedder, exact_hits, word_hits)
    exact_hits.sort(key=lambda h: not h.same_case)  # stable: otherwise BM25 or fused order
    # The real text first, then copyright and contents pages; within each, exact spellings
    # (with your capitals first) before words only; and BM25 (or fused) order within that
    # (Python's sort keeps the order of equal keys).
    hits = _regions_before_their_page(sorted(exact_hits + word_hits, key=lambda h: h.front_matter))
    hits = hits[:limit]
    if include_weak:
        weak.sort(key=lambda h: -(h.similarity or 0))
        hits += weak[: max(limit - len(hits), 0)]
    known: dict[str, catalogue.Dates] = {}
    for hit in hits:
        if hit.edition_id not in known:
            known[hit.edition_id] = catalogue.dates(conn, hit.work_id, hit.edition_id)
        hit.dates = known[hit.edition_id]
        _add_next_page(conn, hit)
        _add_mentions(conn, hit)
    for i, hit in enumerate(hits, start=1):
        hit.rank = i
    return hits


# ---- combining keyword and meaning search ---------------------------------------------

RRF_K = 60  # the usual constant: it damps the difference between ranks 1 and 2
MEANING_CANDIDATES = 50
MIN_SIMILARITY = 0.50  # a page found only by meaning must be at least this close
# Just under that cut-off, a page can still be the answer, worded differently: in a small
# library the right page is often the closest one at 0.43 to 0.49. Such a page counts only
# if the reranker, reading the question and the page together, scores it at least
# RESCUE_MIN. The rest are kept as weak matches for a caller that asks for them
# (docs/decisions/0022-rescue-close-pages.md).
RESCUE_FLOOR = 0.30
RESCUE_MIN = 0.05
RESCUE_CANDIDATES = 20  # the closest pages under the cut-off that the reranker reads


def _fuse(conn, query: str, embedder, exact_hits: list[Hit], word_hits: list[Hit]):
    """Reciprocal rank fusion of the keyword ranking and the meaning ranking, per page.

    Each page scores 1/(60 + its keyword rank) + 1/(60 + its meaning rank); a page missing
    from one list just gets nothing from it. Ranks, not raw scores, are combined because
    BM25 scores and cosine similarities are on scales that cannot be compared. Exact
    spellings still come first: a meaning match never outranks your exact words.
    """
    from . import meaning

    near = meaning.nearest(conn, embedder.query(query), embedder.name, MEANING_CANDIDATES)
    if not near:
        return exact_hits, word_hits, []
    keyword_rank = {h.block_id: i for i, h in enumerate(exact_hits + word_hits, start=1)}
    similarity = dict(near)
    ids = ",".join(str(pid) for pid, _ in near)
    rows = {
        r["id"]: r
        for r in _with_text(
            conn.execute(
                f"SELECT {_PASSAGE_COLUMNS} FROM passage_span p{_PASSAGE_JOINS}"
                f" WHERE p.id IN ({ids})"
            )
        )
    }
    meaning_rank: dict[int, int] = {}
    best: dict[int, dict] = {}
    for pid, _ in near:
        row = rows.get(pid)
        if row is None or row["block_id"] in meaning_rank:
            continue
        meaning_rank[row["block_id"]] = len(meaning_rank) + 1
        best[row["block_id"]] = row

    def fused(block_id: int) -> float:
        score = 0.0
        if block_id in keyword_rank:
            score += 1 / (RRF_K + keyword_rank[block_id])
        if block_id in meaning_rank:
            score += 1 / (RRF_K + meaning_rank[block_id])
        return score

    def meaning_hit(block_id: int, row: dict) -> Hit:
        return Hit(
            rank=0,
            exact=False,
            score=0.0,
            work_id=row["work_id"],
            title=row["title"],
            edition_id=row["edition_id"],
            edition_label=row["edition_label"],
            file_page=row["file_page"],
            printed_label=row["printed_label"],
            block_id=block_id,
            snippet=_snippet(row["text"], 0, 0),
            quote=None,
            front_matter=bool(row["front_matter"]),
            matches=0,
            low_quality=row["low_quality"],
            block_kind=row["block_kind"],
            end_cp=row["start_cp"] + len(row["text"]),
            meaning_only=True,
        )

    added, under = [], []
    for block_id, row in best.items():
        if block_id in keyword_rank or similarity[row["id"]] < RESCUE_FLOOR:
            continue
        hit = meaning_hit(block_id, row)
        (added if similarity[row["id"]] >= MIN_SIMILARITY else under).append(hit)
    under = under[:RESCUE_CANDIDATES]  # closest first: ``best`` follows ``near``
    reranker = getattr(embedder, "reranker", None)
    if reranker is not None and under:
        scores = reranker.scores(query, [best[h.block_id]["block_text"] for h in under])
        for hit, score in zip(under, scores, strict=True):
            hit.rerank = round(score, 4)
        added += [h for h in under if h.rerank >= RESCUE_MIN]
    weak = [h for h in under if h.rerank is None or h.rerank < RESCUE_MIN]
    for hit in weak:
        hit.weak = True
    for hit in exact_hits + word_hits + added + weak:
        best_row = best.get(hit.block_id)
        if best_row is not None:
            hit.similarity = round(similarity[best_row["id"]], 4)
    order = lambda h: -fused(h.block_id)  # noqa: E731
    return sorted(exact_hits, key=order), sorted(word_hits + added, key=order), weak


def _regions_before_their_page(hits: list[Hit]) -> list[Hit]:
    """A table or figure that matches goes just before its own page, if that ranks higher.

    The page's text holds the table too, with its columns run together; the table block
    says the same thing with rows and columns, so it should be read first.
    """
    out: list[Hit] = []
    for hit in hits:
        if hit.what is not None:
            page = next(
                (
                    i
                    for i, h in enumerate(out)
                    if h.what is None
                    and h.edition_id == hit.edition_id
                    and h.file_page == hit.file_page
                ),
                None,
            )
            if page is not None:
                out.insert(page, hit)
                continue
        out.append(hit)
    return out


def _describe_region(hit: Hit, row: sqlite3.Row, match_at: int | None, words: list[str]) -> None:
    """Name the table or figure a hit is in, and the cell the query is about.

    A value you typed is named by its row and column ("8,825" -> Rye, 2012). A question
    that names a row and a column gets the one value where they meet ("rye 2012" ->
    8,825), so the number is read from its own row and column, not from a line of text
    where the columns have run together (edge case G5).
    """
    detail = json.loads(row["detail"])
    hit.what = detail.get("label") or row["block_kind"]
    if row["block_kind"] != "table":
        return
    if match_at is not None:
        hit.cell = regions.cell_at(detail, row["block_text"], match_at)
    if hit.cell is None and (found := regions.lookup(detail, words)):
        hit.cell, hit.value = found[:2], found[2]


MAX_MENTIONS = 3


def _add_mentions(conn: sqlite3.Connection, hit: Hit) -> None:
    """Name the tables and figures on other pages that this page points to (and that the
    edition really has): "as Figure 3 shows" on page 40, with Figure 3 on page 41."""
    if hit.block_kind in ("table", "figure"):
        return
    page = conn.execute(
        "SELECT rendition_id, text FROM block WHERE id = ?", (hit.block_id,)
    ).fetchone()
    labels = regions.mentioned(page["text"])
    if not labels:
        return
    where: dict[str, int | None] = {}
    for row in conn.execute(
        "SELECT file_page, detail FROM block WHERE rendition_id = ?"
        " AND kind IN ('table', 'figure') AND detail IS NOT NULL ORDER BY seq",
        (page["rendition_id"],),
    ):
        where.setdefault(json.loads(row["detail"]).get("label"), row["file_page"])
    hit.mentions = [
        (label, where[label])
        for label in labels
        if label in where and where[label] != hit.file_page  # its own caption is not a pointer
    ][:MAX_MENTIONS]


def _add_next_page(conn: sqlite3.Connection, hit: Hit) -> None:
    """If the match is near the end of its page, point to how the next page begins.

    A claim on page 42 can have its exception on page 43; pages are one block each, so
    without this the result would end mid-argument (edge case F1).
    """
    page = conn.execute(
        "SELECT rendition_id, seq, text, kind FROM block WHERE id = ?", (hit.block_id,)
    ).fetchone()
    if page["kind"] in ("table", "figure"):
        return  # a table or figure is whole; its page has its own result
    if len(page["text"][hit.end_cp :].strip()) >= CONTINUES_WITHIN:
        return
    after = conn.execute(  # the next page (tables and figures sit between pages)
        "SELECT file_page, seq, text FROM block WHERE rendition_id = ? AND seq > ?"
        " AND kind = ? ORDER BY seq LIMIT 1",
        (page["rendition_id"], page["seq"], page["kind"]),
    ).fetchone()
    if after is None or not after["text"].strip():
        return
    opening = _one_line(after["text"])
    hit.next_page = after["file_page"] or after["seq"]
    hit.next_opening = opening[:OPENING_CHARS] + ("..." if len(opening) > OPENING_CHARS else "")
