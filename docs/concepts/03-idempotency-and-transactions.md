# 03. Idempotency and transactions

## The idea

Two properties make a data tool safe to use carelessly, which is how people actually use
tools:

* **Idempotent:** doing something twice has the same effect as doing it once. Import the
  same book ten times and you still have one copy. You never need to remember what you
  already imported.
* **Atomic:** a multi-step change happens completely or not at all. If the laptop dies
  halfway through an import, you get no half-imported book.

## How the import works (`archive.py`)

1. **Save the bytes first** (`blobs.py`). Write to a temporary file, `fsync` (force it onto
   the disk), then `os.replace` to its final hash name. A rename on one disk is atomic, so
   the file is either fully there or not there.
2. **Check for the same bytes.** If a live edition already holds this hash, return
   "reused" and stop. That is the idempotency.
3. **Parse outside any transaction.** Parsing is slow and can fail on a bad PDF. Doing it
   first means a failure leaves the database untouched.
4. **One transaction** records the blob, work, edition, rendition, every block, and the
   active-edition pointer. `BEGIN IMMEDIATE` … `COMMIT`; any error means `ROLLBACK`.

A failure between step 1 and step 4 leaves an unreferenced file in the blob store. That
is harmless (it is never shown) and a later "sweep" command can remove it. The reverse
order would be dangerous: a database row pointing at a file that does not exist.

## Settings that protect your data (`db.py`)

* `foreign_keys = ON`: a block cannot point at a rendition that does not exist.
* `journal_mode = WAL`: readers (the future web viewer) never block the writer.
* `synchronous = FULL`: once `COMMIT` returns, the data survives a power cut.
* **Migrations:** the schema is built from numbered SQL files, each applied once inside a
  transaction and recorded in `schema_migrations`. To change the schema later you add
  `0002_….sql`; you never edit `0001`.

## Your choices

* **SQLite** as the archive (recommended, done; see `docs/decisions/0001-sqlite-archive.md`).
* **Bytes before rows** (done): an orphan file is harmless; an orphan row is a broken
  promise.

## Check yourself

1. Why is parsing done *before* the transaction rather than inside it?
2. The import crashes right after the blob is saved. What does the user see on the next
   import of the same file?
3. Why must you never edit `0001_archive.sql` once real data exists?

<details><summary>Answers</summary>

1. Parsing is slow and may fail. Outside the transaction, a failure changes nothing, and
   the database is not locked while a 900-page book is being read.
2. The blob store already has the file (so `put` reports it as not new), no edition holds
   it yet, so the import parses and records it normally. Nothing is duplicated.
3. Migration 1 is recorded as already applied on your real library, so an edit would never
   run there. Your laptop and a fresh install would silently have different schemas.
</details>
