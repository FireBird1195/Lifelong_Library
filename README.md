# Lifelong Library

**A second brain for the decisions in your life.** At every stage of life you face
problems, and for every problem there are books, videos and courses that can help. Lifelong
Library helps you collect that material, pin the exact passages that matter, form a
viewpoint you can defend with evidence, decide, and look back later at how it went.
Without the evidence, we are just people with opinions.

It runs privately on your own computer, keeps every citation pointing at the right page
for life, and never rewrites what you thought at the time.

> **Status:** Phase 2 in progress. The archive, journal, backups, study plan and keyword
> search work today from the command line. A simple app in the browser comes next. See
> [the roadmap](#roadmap).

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

You need [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/). uv installs
Python 3.12 for you if it is missing.

### Windows (PowerShell)

Run each line on its own (Windows PowerShell 5.1 does not support `&&`).

```powershell
winget install --id Git.Git -e                                         # if git is missing
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"  # if uv is missing
# close and reopen PowerShell after installing either one

cd $HOME
git clone https://github.com/FireBird1195/Lifelong_Library.git
cd Lifelong_Library
uv sync
uv run pytest            # should end with "74 passed"
uv run lib --help
```

Now try it on the two sample editions in `tests/fixtures` (invented test material). The
lesson is on page 2 of edition A and moved to page 3 in edition B. The variables save you
copying IDs by hand.

```powershell
$env:LIFELONG_HOME = "$HOME\LibraryDemo"     # a throwaway library for the demo
uv run lib init

$work = (uv run lib add tests\fixtures\edition-A.pdf --title "Window functions" --label A | Select-Object -Last 1).Split()[1]
uv run lib add tests\fixtures\edition-B.pdf --work $work --label B
uv run lib works

$edA = (uv run lib editions $work | Select-Object -First 1).Split()[0]
$anchor = uv run lib pin $edA 2 "Use ROW_NUMBER() to assign one position to each row."
uv run lib open $anchor
#   Window functions, A, file page 2
#     ...n keeps the input rows visible. [Use ROW_NUMBER() to assign ...] Add a unique...
#     (this is an older edition; search now uses a newer one)

$thought = uv run lib think "Always add a tie breaker" --when "2026-12-20T15:45+05:30" --cites "${anchor}:applies"
uv run lib revise $thought "Always add a unique tie breaker"
uv run lib show $thought

$decision = uv run lib decide "Learn SQL windows before pandas" --option SQL --option pandas --chosen SQL --expected "Faster interview prep" --review-after "2027-03-01"
uv run lib review $decision "It worked" --outcome "as expected"
uv run lib journal
uv run lib journal --as-of "2026-12-20T00:00Z"   # what you knew before today: nothing yet

uv run lib delete-work $work
uv run lib open $anchor                          # now "unavailable"
Remove-Item Env:LIFELONG_HOME                    # back to your real library
```

Note `"${anchor}:applies"`: in PowerShell, `"$anchor:applies"` would be read as a
different variable, so the braces matter.

### macOS or Linux (bash, zsh)

```bash
git clone https://github.com/FireBird1195/Lifelong_Library.git && cd Lifelong_Library
uv sync && uv run pytest
export LIFELONG_HOME="$HOME/LibraryDemo"
uv run lib init
work=$(uv run lib add tests/fixtures/edition-A.pdf --title "Window functions" --label A | tail -1 | cut -d' ' -f2)
uv run lib add tests/fixtures/edition-B.pdf --work "$work" --label B
edA=$(uv run lib editions "$work" | head -1 | cut -d' ' -f1)
anchor=$(uv run lib pin "$edA" 2 "Use ROW_NUMBER() to assign one position to each row.")
uv run lib open "$anchor"
```

### Search

```powershell
uv run lib search "ROW_NUMBER()"            # exact spellings first, marked [exact]
uv run lib search "tie breaker" --exact     # only pages with that exact text
```

Each exact hit prints a ready-made `lib pin` command, so a search result becomes a
citation in one step.

### Your study plan

```powershell
uv run lib plan import "C:\path\to\plan.json"   # your private plan; never committed
uv run lib plan month 1
uv run lib plan link M01-A wrk_...               # study this assignment from this work
uv run lib plan log M01-C03 practice --result hard
uv run lib plan progress
```

### Backups

Back up to a folder on another disk, and practise restoring:

```powershell
uv run lib backup E:\LifelongBackup     # a consistent snapshot; files are copied once
uv run lib drill E:\LifelongBackup      # restore to a temp folder and check everything
uv run lib backups E:\LifelongBackup    # list snapshots and the last drill result
uv run lib restore E:\LifelongBackup $HOME\LibraryRestored   # never overwrites
```

See `docs/concepts/06-backups-you-can-trust.md` for why each step exists.

Your real library lives in `~/LibraryData` (on Windows, `C:\Users\<you>\LibraryData`)
unless you set `LIFELONG_HOME`. It is never committed.

## How it is built

```
src/lifelong/
  migrations/0001_archive.sql   the schema: tables, integrity triggers, views
  db.py          opening SQLite safely (WAL, foreign keys, full sync) and migrations
  blobs.py       content-addressed file store with atomic writes
  parsers/       turn bytes into ordered blocks (pypdf today, one block per page)
  archive.py     idempotent, all-or-nothing import of works and editions
  anchors.py     pin and verify exact-quote citations
  backup.py      snapshots, verification, restore and restore drills
  plan.py        the study plan: snapshots, links to works, study events
  search.py      keyword search (FTS5 + BM25) with an exact-spelling check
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

1. **Archive and journal** (this phase): import, cite, write, review, back up, and
   import the study plan.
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
