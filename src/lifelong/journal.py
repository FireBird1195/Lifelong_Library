"""Your journal: thoughts, beliefs, decisions and reviews of decisions.

The journal is append-only. Changing an entry adds a new *revision*; the old one stays.
Every revision has two times:

* ``occurred_at``: when the thing happened ("I decided this on Monday").
* ``recorded_at``: when you wrote it down (set by the app, never by you).

Keeping both lets the app answer two different questions honestly:

* "What did I decide on Monday?"           -> filter by occurred_at
* "What did I *know* on Monday?"           -> filter by recorded_at (see ``as_of``)

A later edit can never rewrite what you knew earlier, because the earlier revision is
still there with its own recorded_at.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from . import db as dbmod
from .clock import offset_text, parse_moment, to_utc_text, utc_now
from .ids import new_id

KINDS = ("thought", "belief", "decision", "review")
RELATIONS = ("supports", "disputes", "applies", "inspired")


@dataclass
class Revision:
    entry_id: str
    kind: str
    revision_id: str
    revision: int
    body: str
    data: dict
    author: str
    occurred_at: str
    occurred_tz: str
    recorded_at: str
    subject_entry_id: str | None = None
    links: list[tuple[str, str]] = field(default_factory=list)  # (anchor_id, relation)


def _moment(occurred_at: datetime | str | None) -> tuple[str, str]:
    """Return (UTC text, original offset). Defaults to now, in UTC."""
    if occurred_at is None:
        return utc_now(), "+00:00"
    if isinstance(occurred_at, str):
        occurred_at = parse_moment(occurred_at)
    return to_utc_text(occurred_at), offset_text(occurred_at)


def _check_links(links: list[tuple[str, str]]) -> None:
    for _, relation in links:
        if relation not in RELATIONS:
            raise ValueError(f"unknown relation {relation!r}; use one of {', '.join(RELATIONS)}")


def _write_revision(
    conn: sqlite3.Connection,
    entry_id: str,
    number: int,
    body: str,
    data: dict,
    moment: tuple[str, str],
    links: list[tuple[str, str]],
    author: str,
) -> str:
    if not body.strip():
        raise ValueError("an entry needs some text")
    when, tz = moment
    revision_id = new_id("revision")
    conn.execute(
        "INSERT INTO entry_revision (id, entry_id, revision, body, data_json, author,"
        " occurred_at, occurred_tz, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            revision_id,
            entry_id,
            number,
            body,
            json.dumps(data, sort_keys=True),
            author,
            when,
            tz,
            utc_now(),
        ),
    )
    conn.executemany(
        "INSERT INTO entry_link (revision_id, anchor_id, relation) VALUES (?, ?, ?)",
        [(revision_id, anchor_id, relation) for anchor_id, relation in links],
    )
    return revision_id


def add(
    conn: sqlite3.Connection,
    kind: str,
    body: str,
    *,
    data: dict | None = None,
    subject_entry_id: str | None = None,
    occurred_at: datetime | str | None = None,
    links: list[tuple[str, str]] | None = None,
    author: str = "owner",
) -> str:
    """Write a new entry. Returns its ID."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; use one of {', '.join(KINDS)}")
    links = links or []
    _check_links(links)
    entry_id = new_id("entry")
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO entry (id, kind, subject_entry_id, created_at) VALUES (?, ?, ?, ?)",
            (entry_id, kind, subject_entry_id, utc_now()),
        )
        _write_revision(conn, entry_id, 1, body, data or {}, _moment(occurred_at), links, author)
    return entry_id


def think(conn: sqlite3.Connection, body: str, **kwargs) -> str:
    """Write down a thought."""
    return add(conn, "thought", body, **kwargs)


def decide(
    conn: sqlite3.Connection,
    body: str,
    *,
    options: list[str] | None = None,
    chosen: str | None = None,
    expected: str | None = None,
    review_after: str | None = None,
    **kwargs,
) -> str:
    """Record a decision, with what you expect to happen so you can check it later."""
    data = {
        "options": options or [],
        "chosen": chosen,
        "expected": expected,
        "review_after": review_after,  # a date such as 2027-03-01, in your own words
    }
    return add(conn, "decision", body, data=data, **kwargs)


def review(
    conn: sqlite3.Connection,
    decision_id: str,
    body: str,
    *,
    outcome: str | None = None,
    **kwargs,
) -> str:
    """Review a past decision: what actually happened, compared with what you expected."""
    row = conn.execute("SELECT kind FROM entry WHERE id = ?", (decision_id,)).fetchone()
    if row is None:
        raise KeyError(f"no entry with id {decision_id}")
    if row["kind"] != "decision":
        raise ValueError(f"{decision_id} is a {row['kind']}, not a decision")
    return add(
        conn,
        "review",
        body,
        data={"outcome": outcome},
        subject_entry_id=decision_id,
        **kwargs,
    )


def revise(
    conn: sqlite3.Connection,
    entry_id: str,
    body: str,
    *,
    data: dict | None = None,
    occurred_at: datetime | str | None = None,
    links: list[tuple[str, str]] | None = None,
    author: str = "owner",
) -> str:
    """Append a new revision. The earlier ones are kept. Returns the new revision's ID.

    ``data`` and ``occurred_at`` carry over from the previous revision unless you give them.
    Links do not carry over: each revision names the evidence it relies on.
    """
    links = links or []
    _check_links(links)
    with dbmod.Transaction(conn):
        latest = conn.execute(
            "SELECT revision, data_json, occurred_at, occurred_tz FROM entry_revision"
            " WHERE entry_id = ? ORDER BY revision DESC LIMIT 1",
            (entry_id,),
        ).fetchone()
        if latest is None:
            raise KeyError(f"no entry with id {entry_id}")
        if _is_deleted(conn, entry_id):
            raise KeyError(f"entry {entry_id} was deleted")
        if occurred_at is None:  # same moment as before
            moment = (latest["occurred_at"], latest["occurred_tz"])
        else:
            moment = _moment(occurred_at)
        return _write_revision(
            conn,
            entry_id,
            latest["revision"] + 1,
            body,
            json.loads(latest["data_json"]) if data is None else data,
            moment,
            links,
            author,
        )


def _is_deleted(conn: sqlite3.Connection, entry_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM deletion WHERE target_kind = 'entry' AND target_id = ?", (entry_id,)
        ).fetchone()
        is not None
    )


def delete(conn: sqlite3.Connection, entry_id: str, reason: str = "") -> None:
    """Hide an entry everywhere. Its revisions stay on disk until a purge."""
    with dbmod.Transaction(conn):
        if conn.execute("SELECT 1 FROM entry WHERE id = ?", (entry_id,)).fetchone() is None:
            raise KeyError(f"no entry with id {entry_id}")
        conn.execute(
            "INSERT OR IGNORE INTO deletion (target_kind, target_id, deleted_at, reason)"
            " VALUES ('entry', ?, ?, ?)",
            (entry_id, utc_now(), reason),
        )


# ---- reading --------------------------------------------------------------------------


def _revision_from(conn: sqlite3.Connection, row: sqlite3.Row) -> Revision:
    links = conn.execute(
        "SELECT anchor_id, relation FROM entry_link WHERE revision_id = ? ORDER BY anchor_id",
        (row["revision_id"],),
    ).fetchall()
    return Revision(
        entry_id=row["entry_id"],
        kind=row["kind"],
        revision_id=row["revision_id"],
        revision=row["revision"],
        body=row["body"],
        data=json.loads(row["data_json"]),
        author=row["author"],
        occurred_at=row["occurred_at"],
        occurred_tz=row["occurred_tz"],
        recorded_at=row["recorded_at"],
        subject_entry_id=row["subject_entry_id"],
        links=[(link["anchor_id"], link["relation"]) for link in links],
    )


_SELECT = (
    "SELECT en.id AS entry_id, en.kind, en.subject_entry_id, r.id AS revision_id, r.revision,"
    " r.body, r.data_json, r.author, r.occurred_at, r.occurred_tz, r.recorded_at"
    " FROM entry en JOIN entry_revision r ON r.entry_id = en.id"
)


def history(conn: sqlite3.Connection, entry_id: str) -> list[Revision]:
    """Every revision of an entry, oldest first. Empty if the entry was deleted."""
    if _is_deleted(conn, entry_id):
        return []
    rows = conn.execute(_SELECT + " WHERE en.id = ? ORDER BY r.revision", (entry_id,))
    return [_revision_from(conn, row) for row in rows.fetchall()]


def current(conn: sqlite3.Connection, entry_id: str) -> Revision | None:
    revisions = history(conn, entry_id)
    return revisions[-1] if revisions else None


def entries(conn: sqlite3.Connection, kind: str | None = None) -> list[Revision]:
    """The latest revision of every live entry, newest event first."""
    query = (
        _SELECT + " WHERE r.revision = (SELECT max(r2.revision) FROM entry_revision r2"
        "                       WHERE r2.entry_id = en.id)"
        " AND NOT EXISTS (SELECT 1 FROM deletion d"
        "                 WHERE d.target_kind = 'entry' AND d.target_id = en.id)"
    )
    args: tuple = ()
    if kind is not None:
        query += " AND en.kind = ?"
        args = (kind,)
    rows = conn.execute(query + " ORDER BY r.occurred_at DESC, en.id", args).fetchall()
    return [_revision_from(conn, row) for row in rows]


def as_of(conn: sqlite3.Connection, moment: datetime | str) -> list[Revision]:
    """What your journal said at ``moment``: for each entry, the revision you had then.

    Entries written after ``moment`` are left out, and so are revisions recorded after it.
    Entries deleted since are left out too: a deletion is a promise to stop showing them.
    """
    when, _ = _moment(moment)
    rows = conn.execute(
        _SELECT + " WHERE r.recorded_at <= ?"
        " AND r.revision = (SELECT max(r2.revision) FROM entry_revision r2"
        "                   WHERE r2.entry_id = en.id AND r2.recorded_at <= ?)"
        " AND NOT EXISTS (SELECT 1 FROM deletion d"
        "                 WHERE d.target_kind = 'entry' AND d.target_id = en.id)"
        " ORDER BY r.occurred_at DESC, en.id",
        (when, when),
    ).fetchall()
    return [_revision_from(conn, row) for row in rows]


def reviews_of(conn: sqlite3.Connection, decision_id: str) -> list[Revision]:
    return [r for r in entries(conn, "review") if r.subject_entry_id == decision_id]
