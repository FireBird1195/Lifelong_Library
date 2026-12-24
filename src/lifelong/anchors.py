"""Citations that survive new editions, re-parsing and re-indexing.

``pin`` saves an exact quote from one page of one edition.
``resolve`` reopens it later and checks, every time, that:

* the work and edition have not been deleted,
* the stored quote is still exactly at the stored offsets of that exact block.

If any check fails, the answer is "unavailable" or "mismatch". It never jumps to a
similar sentence in another edition.
"""

import re
import sqlite3
import unicodedata
from dataclasses import dataclass

from . import db as dbmod
from .clock import utc_now
from .ids import new_id
from .parsers import describe_location, unit_name

CONTEXT_CHARS = 32


class QuoteError(ValueError):
    """The quote is missing from the page or appears more than once."""


@dataclass
class Resolution:
    status: str  # ok | unavailable | mismatch
    anchor_id: str
    work_title: str | None = None
    edition_id: str | None = None
    edition_label: str | None = None
    file_page: int | None = None
    printed_label: str | None = None
    quote: str | None = None
    prefix: str | None = None
    suffix: str | None = None
    is_current_edition: bool | None = None
    reason: str = ""  # for the owner's eyes only; the public status stays generic

    block_kind: str = "page"

    @property
    def location(self) -> str:
        if self.block_kind == "page" and self.printed_label:
            return f"file page {self.file_page} (printed page {self.printed_label})"
        return describe_location(self.block_kind, self.file_page, self.printed_label)


# Characters that look alike on screen and that keyboards type differently: a straight
# apostrophe on your keyboard, a curly one in the book.
LOOKALIKES = ("'\u2018\u2019", '"\u201c\u201d')


def _char_pattern(char: str) -> str:
    group = next((g for g in LOOKALIKES if char in g), None)
    if group:
        return f"[{re.escape(group)}]"
    # An accented letter can be stored as one character (é) or as a letter plus a
    # combining accent (e + \u0301). They look identical, so either form matches.
    decomposed = unicodedata.normalize("NFD", char)
    if decomposed != char:
        return f"(?:{re.escape(char)}|{re.escape(decomposed)})"
    return re.escape(char)


def _word_pattern(word: str) -> str:
    return "".join(_char_pattern(char) for char in unicodedata.normalize("NFC", word))


def typed_pattern(text: str) -> str:
    """A regular expression for ``text`` as a person would type it.

    PDFs disagree about invisible things: some books extract with a tab between every
    word, others break lines mid-sentence, and most use curly quotes. You cannot see the
    difference on screen, so a citation must not depend on it. So any run of spaces, tabs
    or line breaks matches wherever you typed a space, straight and curly quotes match
    each other, and an accented letter matches whether it is stored as one character or
    as a letter plus a combining accent. Every letter, digit and other punctuation mark
    must still match exactly.
    """
    return r"\s+".join(_word_pattern(word) for word in text.split())


def quote_pattern(quote: str) -> re.Pattern[str]:
    """Your quote as typed (see ``typed_pattern``); case must match."""
    return re.compile(typed_pattern(quote))


def pin(conn: sqlite3.Connection, edition_id: str, file_page: int, quote: str) -> str:
    """Save a citation to ``quote`` on ``file_page`` of ``edition_id``. Returns the anchor ID."""
    if not quote.strip():
        raise QuoteError("the quote is empty")
    block = conn.execute(
        "SELECT b.id, b.text, b.kind FROM block b"
        " JOIN rendition r ON r.id = b.rendition_id"
        " WHERE r.edition_id = ? AND b.file_page = ?"
        " ORDER BY r.created_at DESC, r.rowid DESC LIMIT 1",
        (edition_id, file_page),
    ).fetchone()
    if block is None:
        raise QuoteError(f"edition {edition_id} has no page {file_page}")
    text, where = block["text"], f"{unit_name(block['kind'])} {file_page}"
    matches = list(quote_pattern(quote).finditer(text))
    if not matches:
        raise QuoteError(f"the quote is not on {where}; copy it exactly from there")
    if len(matches) > 1:
        raise QuoteError(f"the quote appears {len(matches)} times on {where}; include more words")
    # Store the page's own characters, not what was typed: the citation must match the page
    # exactly, tabs and line breaks included. Indices are Unicode code points, like SQLite's.
    start, end = matches[0].span()
    quote = text[start:end]
    anchor_id = new_id("anchor")
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO anchor (id, block_id, start_cp, end_cp, quote, prefix, suffix,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                anchor_id,
                block["id"],
                start,
                end,
                quote,
                text[max(0, start - CONTEXT_CHARS) : start],
                text[end : end + CONTEXT_CHARS],
                utc_now(),
            ),
        )
    return anchor_id


def resolve(conn: sqlite3.Connection, anchor_id: str) -> Resolution:
    """Reopen a citation, verifying it from scratch."""
    row = conn.execute(
        "SELECT a.*, b.text AS block_text, b.file_page, b.printed_label, b.kind AS block_kind,"
        " e.id AS edition_id, e.label AS edition_label, e.work_id, w.title AS work_title,"
        " ar.edition_id AS active_edition_id,"
        " EXISTS (SELECT 1 FROM live_edition le WHERE le.id = e.id) AS is_live"
        " FROM anchor a"
        " JOIN block b ON b.id = a.block_id"
        " JOIN rendition r ON r.id = b.rendition_id"
        " JOIN edition e ON e.id = r.edition_id"
        " JOIN work w ON w.id = e.work_id"
        " LEFT JOIN active_rendition ar ON ar.work_id = e.work_id"
        " WHERE a.id = ?",
        (anchor_id,),
    ).fetchone()
    if row is None:
        return Resolution(status="unavailable", anchor_id=anchor_id, reason="no such anchor")
    if not row["is_live"]:
        return Resolution(status="unavailable", anchor_id=anchor_id, reason="source deleted")

    text, start, end = row["block_text"], row["start_cp"], row["end_cp"]
    found = Resolution(
        status="ok",
        anchor_id=anchor_id,
        work_title=row["work_title"],
        edition_id=row["edition_id"],
        edition_label=row["edition_label"],
        file_page=row["file_page"],
        printed_label=row["printed_label"],
        block_kind=row["block_kind"],
        quote=row["quote"],
        prefix=row["prefix"],
        suffix=row["suffix"],
        is_current_edition=row["edition_id"] == row["active_edition_id"],
    )
    if text[start:end] != row["quote"]:
        found.status = "mismatch"
        found.reason = "stored quote no longer matches its block"
    return found
