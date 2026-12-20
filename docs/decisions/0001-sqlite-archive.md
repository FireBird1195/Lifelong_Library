# 0001. SQLite is the archive

* **Status:** accepted
* **Date:** 2026-12-20

## Context

The archive holds the evidence everything else depends on: works, editions, page text,
citations and the journal. It runs on one Windows laptop (16 GB RAM), must survive power
cuts, must be easy to back up, and must still open in 30 years.

## Options

1. **SQLite**: one file, no server, transactions, STRICT typing, triggers, FTS5 search
   built in. The Library of Congress lists it as a recommended storage format.
2. **PostgreSQL**: more powerful, but a server to install, run, upgrade and back up.
3. **Plain files (Markdown/JSON)**: readable forever, but no transactions, no integrity
   rules, and search must be built separately.

## Decision

SQLite, opened with foreign keys on, WAL mode and full sync, and evolved only through
numbered migrations. Original files live beside it in a content-addressed blob store,
not inside the database.

## Consequences

* Backups are one database file plus the blob folder (the backup step uses SQLite's
  online backup API, never a plain copy of a live file).
* One writer at a time. Fine for one person; the web viewer will read concurrently
  thanks to WAL.
* Integrity rules (immutability, quote checks) live in the schema, so even a buggy future
  script cannot rewrite history.

## Revisit if

The library needs several simultaneous writers or devices writing at once.
