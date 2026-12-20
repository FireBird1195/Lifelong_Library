"""The database schema and the blob store."""

import sqlite3

import pytest

from lifelong import db
from lifelong.blobs import BlobStore, sha256_file


def test_migrations_run_once(tmp_path):
    path = tmp_path / "a.sqlite"
    conn = db.connect(path)
    names = [r["name"] for r in conn.execute("SELECT name FROM schema_migrations")]
    assert names == ["0001_archive.sql"]
    assert db.migrate(conn) == []  # second run applies nothing
    conn.close()
    assert db.migrate(db.connect(path)) == []


def test_settings_that_protect_data(tmp_path):
    conn = db.connect(tmp_path / "a.sqlite")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL


def test_transaction_rolls_back_everything(tmp_path):
    conn = db.connect(tmp_path / "a.sqlite")
    with pytest.raises(RuntimeError), db.Transaction(conn):
        conn.execute(
            "INSERT INTO work (id, title, kind, created_at) VALUES ('w1', 't', 'book', 'x')"
        )
        raise RuntimeError("power cut, say")
    assert conn.execute("SELECT count(*) FROM work").fetchone()[0] == 0


def test_strict_tables_reject_wrong_types(tmp_path):
    conn = db.connect(tmp_path / "a.sqlite")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO blob (sha256, size_bytes, media_type, stored_at)"
            " VALUES ('ab', 'big', 'x', 'y')"
        )


def test_blob_store_is_content_addressed(tmp_path, edition_a):
    store = BlobStore(tmp_path / "blobs")
    sha, size, new = store.put(edition_a)
    assert sha == sha256_file(edition_a)
    assert size == edition_a.stat().st_size
    assert new is True
    assert store.path_for(sha).read_bytes() == edition_a.read_bytes()
    assert store.put(edition_a)[2] is False  # same bytes, stored once
    assert store.verify(sha)
    assert not list((tmp_path / "blobs" / "_staging").iterdir())


def test_blob_store_notices_damage(tmp_path, edition_a):
    store = BlobStore(tmp_path / "blobs")
    sha, _, _ = store.put(edition_a)
    target = store.path_for(sha)
    target.chmod(0o644)
    target.write_bytes(b"bit rot")
    assert not store.verify(sha)


def test_blob_store_rejects_bad_hashes(tmp_path):
    store = BlobStore(tmp_path / "blobs")
    with pytest.raises(ValueError):
        store.path_for("../../etc/passwd")
