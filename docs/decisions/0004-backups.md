# 0004. Snapshots with the SQLite backup API, files stored once, drills recorded

* **Status:** accepted
* **Date:** 2026-12-20

## Context

The archive is the only copy of your journal and citations. It runs on one laptop. Backups
must be consistent while the library is open, cheap to repeat, verifiable, and restorable
without risking the live library.

## Options

1. **Copy the folder** (Explorer, robocopy, OneDrive sync): simple, but can copy a SQLite
   database mid-write and miss the WAL file.
2. **`VACUUM INTO`**: consistent, but rewrites the whole database each time and gives no
   manifest or file deduplication on its own.
3. **SQLite online backup API + content-addressed file copies + manifest**, with restic for
   encrypted off-site copies later.

## Decision

Option 3. Each snapshot holds a consistent database copy and a manifest with its hash and
record counts. Original files are stored once by hash and shared across snapshots.
Snapshots appear atomically. Deletions are kept in an append-only `tombstones.jsonl` and
reapplied on every restore. `lib drill` restores into a temporary folder, checks it, and
records the result.

## Consequences

* The database is copied whole each time. Fine for years (text for thousands of books is a
  few hundred MB); revisit with incremental tools if a backup takes over a minute.
* Snapshots accumulate. A pruning rule (keep daily for a week, weekly for a year, monthly
  forever) comes later.
* Off-site and encryption are not solved here; restic will add both.

## Revisit if

The library outgrows a single SQLite file, or a drill takes longer than a few minutes.
