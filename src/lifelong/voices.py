"""Whose view a cited passage is.

Books quote the views they argue against: "Many people say a house is your biggest
asset" may be the sentence the author spends a chapter refuting. A citation that loses
this turns the author's target into the author's advice. So each citation (anchor) can
carry a *voice*:

* ``author``: the author's own view
* ``opposing``: a view the author argues against
* ``reported``: quoted or reported without taking a side
* ``character``: a character, interviewee or other speaker
* ``hypothetical``: an example or a what-if

Voices are facts with a source, like catalogue facts (note 11): ``owner`` is you,
``model`` a model's suggestion (Phase 4). Yours always wins, and every change is kept.
A citation without a voice says so; nothing assumes it is the author's view.
"""

import sqlite3
from dataclasses import dataclass

from . import db as dbmod
from .clock import utc_now

VOICES = {
    "author": "the author's own view",
    "opposing": "a view the author argues against",
    "reported": "quoted or reported without taking a side",
    "character": "a character, interviewee or other speaker",
    "hypothetical": "an example or a what-if",
}
RANK = {"owner": 2, "model": 1}


class VoiceError(ValueError):
    """An unknown voice, or a citation that does not exist."""


@dataclass
class Voice:
    value: str
    source: str
    recorded_at: str

    def describe(self) -> str:
        who = "you" if self.source == "owner" else "a model's suggestion; confirm or correct it"
        return f"{VOICES[self.value]} (from {who})"


def set_voice(
    conn: sqlite3.Connection, anchor_id: str, voice: str, *, source: str = "owner"
) -> None:
    if voice not in VOICES:
        raise VoiceError(f"unknown voice {voice!r}; use one of {', '.join(VOICES)}")
    if conn.execute("SELECT 1 FROM anchor WHERE id = ?", (anchor_id,)).fetchone() is None:
        raise VoiceError(f"no citation with id {anchor_id}")
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO anchor_fact (anchor_id, field, value, source, recorded_at)"
            " VALUES (?, 'voice', ?, ?, ?)",
            (anchor_id, voice, source, utc_now()),
        )


def history(conn: sqlite3.Connection, anchor_id: str) -> list[Voice]:
    rows = conn.execute(
        "SELECT value, source, recorded_at FROM anchor_fact"
        " WHERE anchor_id = ? AND field = 'voice' ORDER BY recorded_at, id",
        (anchor_id,),
    ).fetchall()
    return [Voice(*row) for row in rows]


def voice_of(conn: sqlite3.Connection, anchor_id: str) -> Voice | None:
    """The current voice: yours over a model's, newest within each. None if never set."""
    best = None
    for voice in history(conn, anchor_id):
        if best is None or RANK[voice.source] >= RANK[best.source]:
            best = voice
    return best
