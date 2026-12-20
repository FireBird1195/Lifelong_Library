"""Whose view a citation is, and what may ever reach a model (edge-case P0 fields)."""

import sqlite3

import pytest
from typer.testing import CliRunner

from lifelong import anchors, journal, privacy, voices
from lifelong.cli import app

QUOTE = "Use ROW_NUMBER() to assign one position to each row."


@pytest.fixture
def cited(lib, edition_a):
    receipt = lib.add_file(edition_a)
    return lib, receipt.edition_id, anchors.pin(lib.conn, receipt.edition_id, 2, QUOTE)


# ---- voice ------------------------------------------------------------------------------


def test_a_citation_has_no_voice_until_someone_says(cited):
    lib, _, anchor = cited
    assert voices.voice_of(lib.conn, anchor) is None


def test_your_voice_beats_a_models_suggestion_and_history_is_kept(cited):
    lib, _, anchor = cited
    voices.set_voice(lib.conn, anchor, "author", source="model")
    assert voices.voice_of(lib.conn, anchor).source == "model"
    voices.set_voice(lib.conn, anchor, "opposing")
    voices.set_voice(lib.conn, anchor, "reported", source="model")  # later, still loses
    now = voices.voice_of(lib.conn, anchor)
    assert (now.value, now.source) == ("opposing", "owner")
    assert "argues against (from you)" in now.describe()
    assert [v.value for v in voices.history(lib.conn, anchor)] == [
        "author",
        "opposing",
        "reported",
    ]


def test_bad_voices_are_refused_by_the_app_and_the_database(cited):
    lib, _, anchor = cited
    with pytest.raises(voices.VoiceError, match="unknown voice"):
        voices.set_voice(lib.conn, anchor, "sarcastic")
    with pytest.raises(voices.VoiceError, match="no citation"):
        voices.set_voice(lib.conn, "anc_missing", "author")
    with pytest.raises(sqlite3.IntegrityError):
        lib.conn.execute(
            "INSERT INTO anchor_fact (anchor_id, field, value, source, recorded_at)"
            " VALUES (?, 'voice', 'sarcastic', 'owner', '2026-01-01T00:00:00Z')",
            (anchor,),
        )
    voices.set_voice(lib.conn, anchor, "author")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE anchor_fact SET value = 'opposing'")
    with pytest.raises(sqlite3.IntegrityError, match="permanent"):
        lib.conn.execute("DELETE FROM anchor_fact")


# ---- privacy ----------------------------------------------------------------------------


def test_entries_are_private_by_default_and_changes_are_kept(lib):
    entry = journal.think(lib.conn, "My blood test results came back")
    assert privacy.level_of(lib.conn, entry) == "private"
    privacy.set_level(lib.conn, entry, "sensitive")
    privacy.set_level(lib.conn, entry, "cloud_permitted")
    assert privacy.level_of(lib.conn, entry) == "cloud_permitted"
    assert [c.level for c in privacy.changes(lib.conn, entry)] == ["sensitive", "cloud_permitted"]
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE entry_privacy SET level = 'private'")


def test_a_new_entry_can_start_sensitive_all_or_nothing(lib):
    entry = journal.think(lib.conn, "Grief notes", privacy="sensitive")
    assert privacy.level_of(lib.conn, entry) == "sensitive"
    before = lib.conn.execute("SELECT count(*) FROM entry").fetchone()[0]
    with pytest.raises(ValueError, match="unknown privacy level"):
        journal.think(lib.conn, "Typo in the level", privacy="secret")
    assert lib.conn.execute("SELECT count(*) FROM entry").fetchone()[0] == before


@pytest.mark.parametrize(
    "level, local, cloud",
    [("private", True, False), ("sensitive", False, False), ("cloud_permitted", True, True)],
)
def test_what_each_entry_level_allows(lib, level, local, cloud):
    entry = journal.think(lib.conn, "A note", privacy=level)
    assert privacy.allowed(lib.conn, entry, "local_model") is local
    assert privacy.allowed(lib.conn, entry, "cloud_model") is cloud


def test_a_cloud_request_with_anything_private_is_refused_whole(cited):
    lib, edition, anchor = cited
    shared = journal.think(lib.conn, "Fine to share", privacy="cloud_permitted")
    secret = journal.think(lib.conn, "My salary")  # private by default
    privacy.check(lib.conn, [shared], "cloud_model")
    with pytest.raises(privacy.PrivacyError, match="1 item") as refused:
        privacy.check(lib.conn, [shared, secret], "cloud_model")
    assert secret in str(refused.value) and shared not in str(refused.value)
    # Editions default to private too, and a citation follows its edition.
    with pytest.raises(privacy.PrivacyError, match="2 item"):
        privacy.check(lib.conn, [edition, anchor], "cloud_model")
    privacy.check(lib.conn, [edition, anchor, secret], "local_model")


def test_unknown_and_deleted_records_never_leave(cited):
    lib, edition, anchor = cited
    entry = journal.think(lib.conn, "Shared, then deleted", privacy="cloud_permitted")
    journal.delete(lib.conn, entry)
    for record in (entry, "ent_missing", "ed_missing", "anc_missing", "something"):
        assert not privacy.allowed(lib.conn, record, "local_model")
    work = lib.conn.execute("SELECT work_id FROM edition WHERE id = ?", (edition,)).fetchone()[0]
    lib.delete_work(work)
    assert not privacy.allowed(lib.conn, anchor, "local_model")


# ---- the command line ---------------------------------------------------------------------


def run(runner, *args, ok=True):
    result = runner.invoke(app, list(args))
    assert (result.exit_code == 0) == ok, result.output
    return result.output.strip()


def test_voice_and_privacy_commands(tmp_path, monkeypatch, edition_a):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    run(runner, "add", str(edition_a))
    edition = run(runner, "works").split("active edition ")[1].split()[0]
    anchor = run(runner, "pin", edition, "2", QUOTE, "--voice", "opposing")
    assert "voice: a view the author argues against (from you)" in run(runner, "open", anchor)
    assert "unknown voice" in run(runner, "pin", edition, "2", QUOTE, "--voice", "x", ok=False)
    assert "the author's own view" in run(runner, "voice", anchor, "author")

    plain = run(runner, "pin", edition, "3", "Try reversing the input order.")
    assert "voice: not set" in run(runner, "open", plain)

    thought = run(runner, "think", "Debt advice from this book", "--cites", f"{anchor}:supports")
    shown = run(runner, "show", thought)
    assert f"supports {anchor}  (the author's own view)" in shown
    assert "privacy: private: never sent to a cloud model" in shown

    health = run(runner, "believe", "My blood pressure is high", "--privacy", "sensitive")
    assert f"{health}  belief" in run(runner, "journal") and "[sensitive]" in run(runner, "journal")
    assert "now cloud_permitted" in run(runner, "privacy", thought, "cloud_permitted")
    assert "set to cloud_permitted on" in run(runner, "show", thought)
    assert "unknown privacy level" in run(runner, "privacy", thought, "public", ok=False)
    assert "no entry" in run(runner, "privacy", "ent_missing", "private", ok=False)
    assert "unknown privacy level" in run(runner, "think", "x", "--privacy", "open", ok=False)
