"""What may leave this machine, and for which kind of model.

Nothing is sent anywhere in this phase. This module exists now so that the rule is in
place, and tested, before the first feature that could send anything (Phase 4): every
request to a model must pass ``check`` first, and ``check`` refuses anything not allowed.

Levels for **journal entries** (edge-case field "privacy on entries"):

* ``private`` (the default): a model on this machine may read it; a cloud model may not.
* ``sensitive``: no model reads it, not even a local one. For health, money and grief.
* ``cloud_permitted``: a cloud model may read it too. Only you can set this.

**Editions** already carry ``private`` (default), ``link_only``, ``cloud_permitted`` and
``public_demo`` (note 02): only the last two may go to a cloud model, and ``link_only``
means the text itself is never sent, only a reference.

Changes are recorded, never overwritten, so you can see when an entry was opened up.
"""

import sqlite3
from dataclasses import dataclass

from . import db as dbmod
from .clock import utc_now

ENTRY_LEVELS = {
    "private": "never sent to a cloud model; a model on this machine may read it",
    "sensitive": "never read by any model, local or cloud",
    "cloud_permitted": "may be sent to a cloud model",
}
DEFAULT = "private"
DESTINATIONS = ("local_model", "cloud_model")
_ENTRY_ALLOWS = {
    "private": {"local_model"},
    "sensitive": set(),
    "cloud_permitted": {"local_model", "cloud_model"},
}
_EDITION_ALLOWS = {
    "private": {"local_model"},
    "link_only": set(),
    "cloud_permitted": {"local_model", "cloud_model"},
    "public_demo": {"local_model", "cloud_model"},
}


class PrivacyError(PermissionError):
    """A request would send something its privacy level does not allow."""


@dataclass
class Change:
    level: str
    recorded_at: str


def check_level(level: str) -> None:
    if level not in ENTRY_LEVELS:
        raise ValueError(f"unknown privacy level {level!r}; use one of {', '.join(ENTRY_LEVELS)}")


def set_level(conn: sqlite3.Connection, entry_id: str, level: str) -> None:
    """Change an entry's level. The earlier level stays in its history."""
    with dbmod.Transaction(conn):
        record(conn, entry_id, level)


def record(conn: sqlite3.Connection, entry_id: str, level: str) -> None:
    """Record a level inside the caller's transaction."""
    check_level(level)
    if conn.execute("SELECT 1 FROM entry WHERE id = ?", (entry_id,)).fetchone() is None:
        raise KeyError(f"no entry {entry_id}")
    conn.execute(
        "INSERT INTO entry_privacy (entry_id, level, recorded_at) VALUES (?, ?, ?)",
        (entry_id, level, utc_now()),
    )


def changes(conn: sqlite3.Connection, entry_id: str) -> list[Change]:
    rows = conn.execute(
        "SELECT level, recorded_at FROM entry_privacy WHERE entry_id = ? ORDER BY recorded_at, id",
        (entry_id,),
    ).fetchall()
    return [Change(*row) for row in rows]


def level_of(conn: sqlite3.Connection, entry_id: str) -> str:
    found = changes(conn, entry_id)
    return found[-1].level if found else DEFAULT


def _edition_level(conn: sqlite3.Connection, edition_id: str) -> str | None:
    """The edition's level, or None if it does not exist or was deleted."""
    row = conn.execute(
        "SELECT e.privacy FROM edition e JOIN live_edition le ON le.id = e.id WHERE e.id = ?",
        (edition_id,),
    ).fetchone()
    return row[0] if row else None


def allowed(conn: sqlite3.Connection, record_id: str, destination: str) -> bool:
    """May this entry (``ent_``), edition (``ed_``) or citation (``anc_``) go there?

    Unknown and deleted records are refused: when in doubt, nothing leaves.
    """
    if destination not in DESTINATIONS:
        raise ValueError(f"unknown destination {destination!r}")
    if record_id.startswith("ent_"):
        live = conn.execute(
            "SELECT 1 FROM entry WHERE id = ? AND NOT EXISTS (SELECT 1 FROM deletion"
            " WHERE target_kind = 'entry' AND target_id = entry.id)",
            (record_id,),
        ).fetchone()
        return bool(live) and destination in _ENTRY_ALLOWS[level_of(conn, record_id)]
    if record_id.startswith("anc_"):
        row = conn.execute(
            "SELECT r.edition_id FROM anchor a JOIN block b ON b.id = a.block_id"
            " JOIN rendition r ON r.id = b.rendition_id WHERE a.id = ?",
            (record_id,),
        ).fetchone()
        record_id = row[0] if row else ""
    level = _edition_level(conn, record_id)
    return level is not None and destination in _EDITION_ALLOWS[level]


def check(conn: sqlite3.Connection, record_ids: list[str], destination: str) -> None:
    """Refuse the whole request if any record may not go to ``destination``."""
    refused = [r for r in record_ids if not allowed(conn, r, destination)]
    if refused:
        raise PrivacyError(
            f"not sent: {len(refused)} item(s) may not go to a {destination.replace('_', ' ')}"
            f" ({', '.join(refused)}). Change their privacy level if you mean to."
        )
