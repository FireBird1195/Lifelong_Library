"""Backups: consistent snapshots, verification, restore, drills, and deletions that stick."""

import json
import sqlite3

import pytest

from lifelong import anchors, journal
from lifelong import backup as backups
from lifelong.archive import Library

QUOTE = "Use ROW_NUMBER() to assign one position to each row."


@pytest.fixture
def filled(lib, edition_a, edition_b):
    """A library with two editions, a citation and a journal entry."""
    a = lib.add_file(edition_a, label="A")
    lib.add_file(edition_b, work_id=a.work_id, label="B")
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    journal.think(lib.conn, "Tie breakers matter", links=[(anchor_id, "applies")])
    return lib, a, anchor_id


def test_snapshot_is_complete_and_verifies(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    snap = backups.backup(lib.conn, lib.blobs, dest)
    manifest = backups.read_manifest(snap)
    assert manifest["counts"]["work"] == 1
    assert manifest["counts"]["edition"] == 2
    assert len(manifest["blobs"]) == 2
    assert backups.snapshots(dest) == [snap]
    assert backups.verify_snapshot(dest, snap).ok
    copy = sqlite3.connect(snap / "archive.sqlite")
    assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # one file


def test_files_are_stored_once_across_snapshots(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    first = backups.read_manifest(backups.backup(lib.conn, lib.blobs, dest))
    second = backups.read_manifest(backups.backup(lib.conn, lib.blobs, dest))
    assert first["blobs_copied"] == 2
    assert second["blobs_copied"] == 0
    assert len(backups.snapshots(dest)) == 2


def test_partial_snapshots_are_ignored(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    backups.backup(lib.conn, lib.blobs, dest)
    (dest / "snapshots" / ".partial-20990101T000000Z").mkdir()
    (dest / "snapshots" / "20990101T000000Z").mkdir()  # no manifest: crashed mid-write
    assert len(backups.snapshots(dest)) == 1


def test_verification_catches_damage(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    snap = backups.backup(lib.conn, lib.blobs, dest)
    sha = backups.read_manifest(snap)["blobs"][0]
    damaged = dest / "blobs" / sha[:2] / sha
    damaged.write_bytes(b"bit rot")
    check = backups.verify_snapshot(dest, snap)
    assert not check.ok
    assert "damaged" in check.problems[0]
    assert backups.verify_snapshot(dest, snap, rehash=False).ok  # quick mode misses it

    with (snap / "archive.sqlite").open("ab") as handle:
        handle.write(b"x")
    assert "database copy changed" in backups.verify_snapshot(dest, snap).problems[0]


def test_restore_gives_a_working_library(filled, tmp_path):
    lib, a, anchor_id = filled
    dest = tmp_path / "drive"
    backups.backup(lib.conn, lib.blobs, dest)
    home = backups.restore(dest, tmp_path / "restored")
    with Library(home) as restored:
        assert [w["id"] for w in restored.works()] == [a.work_id]
        found = anchors.resolve(restored.conn, anchor_id)
        assert (found.status, found.file_page) == ("ok", 2)
        assert [e.body for e in journal.entries(restored.conn)] == ["Tie breakers matter"]
        assert restored.blobs.verify(a.sha256)


def test_restore_refuses_to_overwrite(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    backups.backup(lib.conn, lib.blobs, dest)
    target = tmp_path / "occupied"
    target.mkdir()
    (target / "something.txt").write_text("mine")
    with pytest.raises(backups.BackupError, match="not empty"):
        backups.restore(dest, target)


def test_deletions_survive_restoring_an_older_snapshot(filled, tmp_path):
    """Delete after Monday's backup, back up on Tuesday, restore Monday: still deleted."""
    lib, a, anchor_id = filled
    dest = tmp_path / "drive"
    monday = backups.backup(lib.conn, lib.blobs, dest)
    lib.delete_work(a.work_id, "changed my mind")
    backups.backup(lib.conn, lib.blobs, dest)

    home = backups.restore(dest, tmp_path / "restored", monday)
    with Library(home) as restored:
        assert restored.works() == []
        assert anchors.resolve(restored.conn, anchor_id).status == "unavailable"
    tombstones = backups.read_tombstones(dest)
    assert [(t["target_kind"], t["target_id"]) for t in tombstones] == [("work", a.work_id)]


def test_drill_passes_and_is_recorded(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    backups.backup(lib.conn, lib.blobs, dest)
    result = backups.drill(dest)
    assert result["ok"], result["problems"]
    assert result["citations"] == {"ok": 1}
    assert result["blobs_checked"] == 2
    assert backups.last_drill(dest)["ok"] is True


def test_drill_fails_loudly_on_damage(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    snap = backups.backup(lib.conn, lib.blobs, dest)
    sha = backups.read_manifest(snap)["blobs"][0]
    (dest / "blobs" / sha[:2] / sha).unlink()
    result = backups.drill(dest)
    assert result["ok"] is False
    assert "missing file" in result["problems"][0]
    logged = json.loads((dest / "drills.jsonl").read_text().splitlines()[-1])
    assert logged["ok"] is False


def test_backup_sees_uncommitted_wal_data(tmp_path, edition_a):
    """Data still in the WAL file (not yet in the main file) must be in the snapshot."""
    with Library(tmp_path / "home") as lib:
        lib.conn.execute("PRAGMA wal_autocheckpoint = 0")  # keep everything in the WAL
        lib.add_file(edition_a)
        snap = backups.backup(lib.conn, lib.blobs, tmp_path / "drive")
    assert backups.read_manifest(snap)["counts"]["block"] == 3


def test_two_backups_in_one_second_get_distinct_names(filled, tmp_path):
    lib, _, _ = filled
    dest = tmp_path / "drive"
    names = [backups.backup(lib.conn, lib.blobs, dest).name for _ in range(3)]
    assert len(set(names)) == 3
    assert [s.name for s in backups.snapshots(dest)] == sorted(names)
