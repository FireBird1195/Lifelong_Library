"""Catalogue facts: a work's title, author, and when it was written.

Why dates matter (edge cases T1 and T2 in docs/edge-cases.md): a lifetime library holds
advice written decades apart, and advice ages. A search result that says "1997, 29 years
ago" lets you weigh it; one that hides its age invites you to treat it as current.
``recorded_at`` says when you added a book, not when it was written, so the publication
years are separate facts.

Each fact records who says so (``file``, ``guess`` or ``owner``). Your word always wins,
and a guess is shown with a question mark until you confirm it. Facts are append-only, so
correcting a title keeps the old one in the history.
"""

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from . import db as dbmod
from .clock import utc_now
from .parsers import ParsedBlock

WORK_FIELDS = ("title", "author", "first_published")
EDITION_FIELDS = ("edition_published",)
DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
RANK = {"owner": 3, "file": 2, "guess": 1}  # who wins when facts disagree
AGE_WORTH_SAYING = 10  # years; newer sources just show their year


class FactError(ValueError):
    """A fact is malformed or points at nothing."""


@dataclass
class Fact:
    field: str
    value: str
    source: str
    recorded_at: str
    edition_id: str | None = None


@dataclass
class Dates:
    first: str | None  # year first published
    edition: str | None  # year this edition was published
    guessed: bool  # True if the year shown is the app's guess, not yours or the file's

    @property
    def year(self) -> str | None:
        """The year that best says how old the ideas are: first publication if known."""
        value = self.first or self.edition
        return value[:4] if value else None

    def label(self, now_year: int | None = None) -> str:
        """'1997', '1997?', or '1997, 29 years ago' for older sources. '' if unknown."""
        if not self.year:
            return ""
        now_year = now_year or datetime.now(UTC).year
        text = self.year + ("?" if self.guessed else "")
        age = now_year - int(self.year)
        if age >= AGE_WORTH_SAYING:
            text += f", {age} years ago"
        return text


def record(
    conn: sqlite3.Connection,
    work_id: str,
    field: str,
    value: str,
    *,
    source: str = "owner",
    edition_id: str | None = None,
) -> None:
    """Record one fact (in the caller's transaction if one is open)."""
    value = " ".join(str(value).split())
    if field not in WORK_FIELDS + EDITION_FIELDS:
        raise FactError(f"unknown field {field!r}")
    if field in ("first_published", "edition_published") and not DATE.match(value):
        raise FactError(f"{field} must look like 1997, 1997-08 or 1997-08-31, not {value!r}")
    if (field in EDITION_FIELDS) != (edition_id is not None):
        raise FactError(f"{field} is about {'an edition' if field in EDITION_FIELDS else 'a work'}")
    if not value:
        raise FactError(f"{field} cannot be empty")
    if conn.execute("SELECT 1 FROM work WHERE id = ?", (work_id,)).fetchone() is None:
        raise FactError(f"no work with id {work_id}")
    if edition_id is not None:
        found = conn.execute("SELECT work_id FROM edition WHERE id = ?", (edition_id,)).fetchone()
        if found is None or found[0] != work_id:
            raise FactError(f"edition {edition_id} is not an edition of {work_id}")
    conn.execute(
        "INSERT INTO work_fact (work_id, edition_id, field, value, source, recorded_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (work_id, edition_id, field, value, source, utc_now()),
    )
    if field in ("title", "author"):
        best = current(conn, work_id).get(field)
        if best is not None:
            conn.execute(f"UPDATE work SET {field} = ? WHERE id = ?", (best.value, work_id))


def set_facts(conn: sqlite3.Connection, work_id: str, edition_id: str | None = None, **values):
    """Record your own facts, all or none. ``values``: field=value, None to skip."""
    with dbmod.Transaction(conn):
        for field, value in values.items():
            if value is not None:
                record(
                    conn,
                    work_id,
                    field,
                    value,
                    source="owner",
                    edition_id=edition_id if field in EDITION_FIELDS else None,
                )


def history(conn: sqlite3.Connection, work_id: str) -> list[Fact]:
    rows = conn.execute(
        "SELECT field, value, source, recorded_at, edition_id FROM work_fact"
        " WHERE work_id = ? ORDER BY recorded_at, id",
        (work_id,),
    ).fetchall()
    return [Fact(*row) for row in rows]


def current(
    conn: sqlite3.Connection, work_id: str, edition_id: str | None = None
) -> dict[str, Fact]:
    """The winning fact per field: yours over the file's over a guess; newest within each."""
    best: dict[str, Fact] = {}
    for fact in history(conn, work_id):
        if fact.edition_id is not None and fact.edition_id != edition_id:
            continue
        held = best.get(fact.field)
        if held is None or RANK[fact.source] >= RANK[held.source]:
            best[fact.field] = fact
    return best


def dates(conn: sqlite3.Connection, work_id: str, edition_id: str | None) -> Dates:
    facts = current(conn, work_id, edition_id)
    first, edition = facts.get("first_published"), facts.get("edition_published")
    shown = first or edition
    return Dates(
        first=first.value if first else None,
        edition=edition.value if edition else None,
        guessed=bool(shown and shown.source == "guess"),
    )


# ---- guessing publication years from the copyright page ---------------------------------

YEARS = r"((?:1[5-9]|20)\d\d(?:\s*[,\u2013-]\s*(?:1[5-9]|20)\d\d)*)"
# A year must follow the mark directly ("Copyright © 2011", "© 1997, 2011"), so
# "the Copyright Act of 1976" or "the Copyright, Designs and Patents Act 1988" never count.
COPYRIGHT_YEARS = re.compile(r"(?:copyright|\(c\))\s*(?:©\s*)?" + YEARS + r"|©\s*" + YEARS, re.I)
FIRST_PUBLISHED = re.compile(r"first\s+published(?:\s+in)?\s+" + YEARS, re.I)
LOOK_AT = 12  # pages from the front and from the back


def _years(text: str) -> set[int]:
    return {int(y) for y in re.findall(r"\d{4}", text)}


def guess_years(blocks: list[ParsedBlock]) -> tuple[str | None, str | None]:
    """(first published, this edition) from the copyright page, either may be None.

    * "First published in 2020" gives the first year.
    * "Copyright © 1997, 2011" gives first 1997 and this edition 2011; a single
      "Copyright © 2011" gives only this edition's year, because a new edition carries
      its own copyright year and the first one may be older.

    Only pages near the front or back are read, and a year must follow its mark directly,
    so a year in the text ("in 1929 the market crashed") or the name of a law is not taken.
    These are guesses: they are shown with a question mark until you confirm them.
    """
    this_year = datetime.now(UTC).year
    marked: set[int] = set()
    first: set[int] = set()
    for block in blocks[:LOOK_AT] + blocks[-LOOK_AT:]:
        for match in COPYRIGHT_YEARS.finditer(block.text):
            marked |= _years(match.group(0))
        for match in FIRST_PUBLISHED.finditer(block.text):
            first |= _years(match.group(0))
    marked = {y for y in marked if y <= this_year}
    first = {y for y in first if y <= this_year}
    if len(marked) >= 2:
        first.add(min(marked))
    every = marked | first
    return (str(min(first)) if first else None, str(max(every)) if every else None)
