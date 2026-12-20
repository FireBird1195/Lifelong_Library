"""Backups you can trust: snapshot, verify, restore, and practise restoring.

A backup destination is a folder, ideally on another disk (an external drive) or synced
off the laptop. Its layout:

    <dest>/
      blobs/ab/ab12...            original files, stored once by hash, shared by snapshots
      snapshots/20261220T104500Z/
        archive.sqlite            a consistent copy of the database
        manifest.json             what the snapshot contains, with hashes to check it
      tombstones.jsonl            every deletion ever backed up (see below)
      drills.jsonl                one line per restore drill: when, and whether it passed

Three rules make this trustworthy:

1. **Never copy a live database file.** SQLite's backup API copies a consistent snapshot
   even while the database is open, including anything still in the WAL file.
2. **A snapshot is complete or invisible.** It is written under a temporary name and
   renamed into place only after its manifest is written. A crash leaves a ``.partial-``
   folder that every command ignores.
3. **A backup you have not restored is a hope, not a backup.** ``drill`` restores the
   newest snapshot into a temporary folder and checks it end to end.

Tombstones: if you delete a book on Tuesday and restore Monday's snapshot on Wednesday,
the book must stay deleted. Every backup adds its deletions to ``tombstones.jsonl``, and
every restore reapplies all of them.
"""

import json
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import anchors
from . import db as dbmod
from .blobs import BlobStore, sha256_file
from .clock import utc_now

FORMAT = 1
COUNTED = (
    "work",
    "edition",
    "rendition",
    "block",
    "anchor",
    "entry",
    "entry_revision",
    "deletion",
)


class BackupError(RuntimeError):
    """A backup, verification or restore could not be completed safely."""


@dataclass
class Check:
    """The result of verifying a snapshot or a library."""

    ok: bool = True
    problems: list[str] = field(default_factory=list)
    checked_blobs: int = 0

    def fail(self, problem: str) -> None:
        self.ok = False
        self.problems.append(problem)


def _app_version() -> str:
    try:
        return version("lifelong-library")
    except PackageNotFoundError:  # pragma: no cover - running from a bare checkout
        return "unknown"


def _write_atomic(path: Path, text: str) -> None:
    """Write a small text file so readers see the old version or the new, never half."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in COUNTED}


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT coalesce(max(version), 0) FROM schema_migrations").fetchone()[0]


def snapshots(dest: Path) -> list[Path]:
    """Complete snapshots in ``dest``, oldest first."""
    folder = Path(dest) / "snapshots"
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.iterdir()
        if p.is_dir() and not p.name.startswith(".") and (p / "manifest.json").is_file()
    )


def read_manifest(snapshot: Path) -> dict:
    return json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))


# ---- taking a backup ------------------------------------------------------------------


def backup(conn: sqlite3.Connection, blobs: BlobStore, dest: Path) -> Path:
    """Take a snapshot of the library into ``dest``. Returns the snapshot folder."""
    dest = Path(dest)
    (dest / "snapshots").mkdir(parents=True, exist_ok=True)
    backup_blobs = BlobStore(dest / "blobs")

    name = _free_name(dest / "snapshots", datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
    partial = dest / "snapshots" / f".partial-{name}"
    partial.mkdir()
    try:
        db_copy = partial / "archive.sqlite"
        target = sqlite3.connect(str(db_copy))
        try:
            conn.backup(target)  # consistent, even with the WAL and other readers
            target.execute("PRAGMA journal_mode = DELETE")  # one self-contained file
        finally:
            target.close()

        snap = sqlite3.connect(str(db_copy))
        snap.row_factory = sqlite3.Row
        try:
            shas = [r[0] for r in snap.execute("SELECT sha256 FROM blob ORDER BY sha256")]
            snapshot_counts = counts(snap)
            snapshot_schema = schema_version(snap)
            tombstones = [
                dict(r)
                for r in snap.execute(
                    "SELECT target_kind, target_id, deleted_at, reason FROM deletion"
                )
            ]
        finally:
            snap.close()

        copied = 0
        for sha in shas:
            if not backup_blobs.path_for(sha).exists():
                stored_sha, _, _ = backup_blobs.put(blobs.path_for(sha))
                if stored_sha != sha:
                    raise BackupError(f"blob {sha} is damaged in the library (hash changed)")
                copied += 1

        _merge_tombstones(dest, tombstones)

        manifest = {
            "format": FORMAT,
            "created_at": utc_now(),
            "app_version": _app_version(),
            "schema_version": snapshot_schema,
            "sqlite_sha256": sha256_file(db_copy),
            "counts": snapshot_counts,
            "blobs": shas,
            "blobs_copied": copied,
        }
        _write_atomic(partial / "manifest.json", json.dumps(manifest, indent=2) + "\n")
        final = dest / "snapshots" / name
        os.replace(partial, final)  # the snapshot appears complete, or not at all
        return final
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def _free_name(folder: Path, base: str) -> str:
    """``base``, or ``base-2``, ``base-3``... if two backups land in the same second."""
    name, n = base, 1
    while (folder / name).exists() or (folder / f".partial-{name}").exists():
        n += 1
        name = f"{base}-{n}"
    return name


def _tombstone_key(row: dict) -> tuple[str, str]:
    return row["target_kind"], row["target_id"]


def read_tombstones(dest: Path) -> list[dict]:
    path = Path(dest) / "tombstones.jsonl"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _merge_tombstones(dest: Path, new: list[dict]) -> None:
    merged = {_tombstone_key(t): t for t in read_tombstones(dest)}
    for t in new:
        merged.setdefault(_tombstone_key(t), t)
    lines = [json.dumps(merged[k], sort_keys=True) for k in sorted(merged)]
    _write_atomic(Path(dest) / "tombstones.jsonl", "".join(f"{line}\n" for line in lines))


# ---- verifying ------------------------------------------------------------------------


def verify_database(conn: sqlite3.Connection, check: Check) -> None:
    result = conn.execute("PRAGMA integrity_check").fetchall()
    if [r[0] for r in result] != ["ok"]:
        check.fail("database integrity check failed: " + "; ".join(r[0] for r in result[:5]))
    broken = conn.execute("PRAGMA foreign_key_check").fetchall()
    if broken:
        check.fail(f"{len(broken)} rows point at records that do not exist")


def verify_blobs(store: BlobStore, shas: list[str], check: Check, *, rehash: bool) -> None:
    for sha in shas:
        path = store.path_for(sha)
        if not path.exists():
            check.fail(f"missing file {sha[:12]}…")
        elif rehash and not store.verify(sha):
            check.fail(f"damaged file {sha[:12]}… (its hash changed)")
        check.checked_blobs += 1


def verify_snapshot(dest: Path, snapshot: Path, *, rehash: bool = True) -> Check:
    """Check a snapshot against its manifest, without changing anything."""
    check = Check()
    manifest = read_manifest(snapshot)
    if manifest.get("format") != FORMAT:
        check.fail(f"unknown snapshot format {manifest.get('format')!r}")
        return check
    db_copy = snapshot / "archive.sqlite"
    if not db_copy.is_file():
        check.fail("the database copy is missing")
        return check
    if sha256_file(db_copy) != manifest["sqlite_sha256"]:
        check.fail("the database copy changed since the backup (hash mismatch)")
        return check
    conn = sqlite3.connect(f"{db_copy.resolve().as_uri()}?mode=ro", uri=True)
    try:
        verify_database(conn, check)
        if counts(conn) != manifest["counts"]:
            check.fail("record counts differ from the manifest")
    finally:
        conn.close()
    verify_blobs(BlobStore(Path(dest) / "blobs"), manifest["blobs"], check, rehash=rehash)
    return check


# ---- restoring ------------------------------------------------------------------------


def restore(dest: Path, target: Path, snapshot: Path | None = None) -> Path:
    """Restore a snapshot into ``target``, which must be empty or not exist yet.

    Restoring never overwrites a library: you restore beside it, look, then swap folders.
    """
    dest, target = Path(dest), Path(target)
    if snapshot is None:
        found = snapshots(dest)
        if not found:
            raise BackupError(f"no complete snapshots in {dest}")
        snapshot = found[-1]
    if target.exists() and any(target.iterdir()):
        raise BackupError(f"{target} is not empty; restore into a new folder")

    check = verify_snapshot(dest, snapshot)
    if not check.ok:
        raise BackupError("the snapshot failed verification: " + "; ".join(check.problems))

    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(snapshot / "archive.sqlite", target / "archive.sqlite")
    source_blobs, target_blobs = BlobStore(dest / "blobs"), BlobStore(target / "blobs")
    for sha in read_manifest(snapshot)["blobs"]:
        target_blobs.put(source_blobs.path_for(sha))

    conn = dbmod.connect(target / "archive.sqlite")  # also upgrades an older schema
    try:
        with dbmod.Transaction(conn):
            conn.executemany(
                "INSERT OR IGNORE INTO deletion (target_kind, target_id, deleted_at, reason)"
                " VALUES (:target_kind, :target_id, :deleted_at, :reason)",
                read_tombstones(dest),
            )
    finally:
        conn.close()
    return target


def drill(dest: Path) -> dict:
    """Restore the newest snapshot into a temporary folder, check it, and record the result."""
    dest = Path(dest)
    found = snapshots(dest)
    if not found:
        raise BackupError(f"no complete snapshots in {dest}")
    snapshot = found[-1]
    result = {"at": utc_now(), "snapshot": snapshot.name, "ok": False, "problems": []}
    with tempfile.TemporaryDirectory(prefix="lifelong-drill-", ignore_cleanup_errors=True) as tmp:
        try:
            home = restore(dest, Path(tmp) / "library", snapshot)
            conn = dbmod.connect(home / "archive.sqlite")
            try:
                check = Check()
                verify_database(conn, check)
                shas = [r[0] for r in conn.execute("SELECT sha256 FROM blob")]
                verify_blobs(BlobStore(home / "blobs"), shas, check, rehash=True)
                statuses: dict[str, int] = {}
                for (anchor_id,) in conn.execute("SELECT id FROM anchor").fetchall():
                    status = anchors.resolve(conn, anchor_id).status
                    statuses[status] = statuses.get(status, 0) + 1
                if statuses.get("mismatch"):
                    check.fail(f"{statuses['mismatch']} citations no longer match their text")
                result.update(
                    ok=check.ok,
                    problems=check.problems,
                    counts=counts(conn),
                    citations=statuses,
                    blobs_checked=check.checked_blobs,
                )
            finally:
                conn.close()
        except BackupError as exc:
            result["problems"] = [str(exc)]
    with (dest / "drills.jsonl").open("a", encoding="utf-8", newline="\n") as log:
        log.write(json.dumps(result, sort_keys=True) + "\n")
    return result


def last_drill(dest: Path) -> dict | None:
    path = Path(dest) / "drills.jsonl"
    if not path.exists():
        return None
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return json.loads(lines[-1]) if lines else None
