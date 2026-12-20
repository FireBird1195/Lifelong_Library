# Lifelong Library

A private, local-first record of what you read, what you thought about it, and what you
decided, with citations that still open the right page years later.

> **Status:** Phase 1 (the archive and the journal). Search, the web viewer and AI answers
> come in later phases, each behind a measured gate. See [the roadmap](#roadmap).

## Why this exists

Most "chat with your PDFs" tools answer from loose text chunks. When the book gets a new
edition, the file is re-parsed, or the index is rebuilt, old answers quietly point at the
wrong place, or nowhere. This project starts from the opposite end: **the evidence is
permanent, and everything built on top of it is disposable.**

* Original files are stored once, named by their SHA-256 hash.
* Every citation is an exact quote at exact character offsets in one page of one edition,
  checked every time it is opened. If the check fails, it says so; it never drifts to a
  similar sentence somewhere else.
* Your thoughts, beliefs, decisions and reviews of decisions are append-only, with two
  times each: when it happened, and when you wrote it down. So the app can answer "what
  did I know then?" honestly.
* Deleting something hides it everywhere at once, including old citations.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```bash
git clone https://github.com/FireBird1195/Lifelong_Library.git
cd Lifelong_Library
uv sync
uv run pytest            # 35 tests, under a second
uv run lib --help
```

Try it on the two sample editions in `tests/fixtures` (invented test material). The lesson
is on page 2 of edition A and moved to page 3 in edition B:

```bash
uv run lib init
uv run lib add tests/fixtures/edition-A.pdf --title "Window functions" --label A
#   ready    edition-A.pdf: 3 pages, edition ed_...
#   work wrk_...
uv run lib add tests/fixtures/edition-B.pdf --work wrk_... --label B
uv run lib editions wrk_...
uv run lib pin ed_<A's id> 2 "Use ROW_NUMBER() to assign one position to each row."
#   anc_...
uv run lib open anc_...
#   Window functions, A, file page 2
#     ...n keeps the input rows visible. [Use ROW_NUMBER() to assign ...] Add a unique...
#     (this is an older edition; search now uses a newer one)
uv run lib think "Always add a tie breaker" --when 2026-12-20T15:45+05:30 --cites anc_...:applies
uv run lib decide "Learn SQL windows before pandas" --option SQL --option pandas --chosen SQL \
    --expected "Faster interview prep" --review-after 2027-03-01
uv run lib review ent_<decision id> "It worked" --outcome "as expected"
uv run lib journal --as-of 2026-12-20T00:00Z
```

Your library lives in `~/LibraryData` unless you set `LIFELONG_HOME`. It is never committed.

## How it is built

```
src/lifelong/
  migrations/0001_archive.sql   the schema: tables, integrity triggers, views
  db.py          opening SQLite safely (WAL, foreign keys, full sync) and migrations
  blobs.py       content-addressed file store with atomic writes
  parsers/       turn bytes into ordered blocks (pypdf today, one block per page)
  archive.py     idempotent, all-or-nothing import of works and editions
  anchors.py     pin and verify exact-quote citations
  journal.py     append-only thoughts, beliefs, decisions and reviews
  cli.py         the `lib` command
docs/
  concepts/      short notes explaining each idea, with self-check questions
  decisions/     architecture decision records (why SQLite, why random IDs, ...)
```

The data model, in one line each:

| Record | Named by | What it is |
| --- | --- | --- |
| work | random ID `wrk_` | The book or course as an idea. |
| blob | SHA-256 | The exact bytes of one file. |
| edition | random ID `ed_` | One file of one work (a printing, a version). |
| rendition | random ID `rnd_` | One parse of an edition by one parser version. |
| block | integer | One page (for now) of one rendition. Immutable. |
| anchor | random ID `anc_` | An exact quote at exact offsets in one block. Immutable. |
| entry / revision | `ent_` / `rev_` | Your journal. Revisions are immutable. |
| deletion | (kind, ID) | A tombstone that hides a record everywhere. |

## Roadmap

1. **Archive and journal** (this phase): import, cite, write, review. Backups next.
2. **Search you can check:** FTS5 keyword search with exact-phrase checks, a local web
   viewer that opens the cited page, transcripts, and a 100-question benchmark.
3. **Meaning search:** local embeddings fused with keyword search, kept only if the
   benchmark says it helps.
4. **Answers with evidence:** a model answers only from retrieved evidence and every claim
   carries a citation the app verifies. Local by default; cloud only when you allow it.
5. **Reflection:** decision reviews, spaced re-reading, and a read-only "council" of roles.

## Built with AI, honestly

This codebase is written with Claude (Anthropic) as a pair programmer. The owner sets the
product goals, makes the design choices recorded in `docs/decisions`, reviews every pull
request, and studies the concept notes in `docs/concepts`. Nothing is merged without that
review.

## Privacy

Everything runs on your machine. No network calls happen in this phase. Personal files,
patient records, employer-confidential material and secrets must never be committed; the
test fixtures are invented.
