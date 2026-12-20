"""The journal is append-only and remembers what you knew, when."""

import sqlite3
import time

import pytest

from lifelong import anchors, journal
from lifelong.clock import utc_now

QUOTE = "Use ROW_NUMBER() to assign one position to each row."


def test_thought_keeps_its_time_zone(lib):
    entry = journal.think(
        lib.conn, "Ties need a tie breaker.", occurred_at="2026-12-20T15:45+05:30"
    )
    rev = journal.current(lib.conn, entry)
    assert rev.occurred_at == "2026-12-20T10:15:00.000000Z"
    assert rev.occurred_tz == "+05:30"
    assert rev.revision == 1


def test_naive_times_are_refused(lib):
    with pytest.raises(ValueError, match="time zone"):
        journal.think(lib.conn, "x", occurred_at="2026-12-20T15:45")


def test_revisions_keep_the_past(lib):
    entry = journal.think(lib.conn, "First wording", occurred_at="2026-12-20T15:45+05:30")
    journal.revise(lib.conn, entry, "Better wording")
    revisions = journal.history(lib.conn, entry)
    assert [r.body for r in revisions] == ["First wording", "Better wording"]
    assert revisions[1].occurred_at == revisions[0].occurred_at  # same event, new words
    assert revisions[1].occurred_tz == "+05:30"


def test_revisions_cannot_be_edited_or_removed(lib):
    entry = journal.think(lib.conn, "Original")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE entry_revision SET body = 'changed' WHERE entry_id = ?", (entry,))
    with pytest.raises(sqlite3.IntegrityError, match="permanent"):
        lib.conn.execute("DELETE FROM entry_revision WHERE entry_id = ?", (entry,))


def test_as_of_shows_what_you_knew_then(lib):
    entry = journal.think(lib.conn, "Version one")
    time.sleep(0.01)
    between = utc_now()
    time.sleep(0.01)
    journal.revise(lib.conn, entry, "Version two")
    later = journal.think(lib.conn, "A later thought")

    then = journal.as_of(lib.conn, between)
    assert [r.body for r in then] == ["Version one"]
    now = {r.entry_id: r.body for r in journal.as_of(lib.conn, utc_now())}
    assert now == {entry: "Version two", later: "A later thought"}


def test_decision_and_review(lib):
    decision = journal.decide(
        lib.conn,
        "Use SQLite for the archive",
        options=["SQLite", "Postgres"],
        chosen="SQLite",
        expected="No server to run; one file to back up",
        review_after="2027-06-01",
    )
    reviewed = journal.review(lib.conn, decision, "Still the right call", outcome="as expected")
    rev = journal.current(lib.conn, decision)
    assert rev.data["chosen"] == "SQLite"
    assert [r.entry_id for r in journal.reviews_of(lib.conn, decision)] == [reviewed]


def test_review_must_point_at_a_decision(lib):
    thought = journal.think(lib.conn, "Not a decision")
    with pytest.raises(ValueError, match="not a decision"):
        journal.review(lib.conn, thought, "Hmm")
    with pytest.raises(KeyError):
        journal.review(lib.conn, "ent_missing", "Hmm")
    with pytest.raises(sqlite3.IntegrityError):  # the schema enforces it too
        lib.conn.execute(
            "INSERT INTO entry (id, kind, created_at) VALUES ('ent_x', 'review', 'now')"
        )


def test_entries_link_to_evidence(lib, edition_a):
    a = lib.add_file(edition_a)
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    entry = journal.think(
        lib.conn, "This is why I add an ID column", links=[(anchor_id, "applies")]
    )
    assert journal.current(lib.conn, entry).links == [(anchor_id, "applies")]
    with pytest.raises(ValueError, match="unknown relation"):
        journal.think(lib.conn, "x", links=[(anchor_id, "likes")])
    with pytest.raises(sqlite3.IntegrityError):
        journal.think(lib.conn, "x", links=[("anc_missing", "supports")])


def test_deleted_entries_disappear(lib):
    entry = journal.think(lib.conn, "Delete me")
    journal.delete(lib.conn, entry)
    assert journal.history(lib.conn, entry) == []
    assert journal.entries(lib.conn) == []
    assert journal.as_of(lib.conn, utc_now()) == []
    with pytest.raises(KeyError):
        journal.revise(lib.conn, entry, "too late")
