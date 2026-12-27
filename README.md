# Lifelong Library

**A second brain for the decisions in your life.** At every stage of life you face
problems, and for every problem there are books, videos and courses that can help. Lifelong
Library helps you collect that material, pin the exact passages that matter, form a
viewpoint you can defend with evidence, decide, and look back later at how it went.
Without the evidence, we are just people with opinions.

It runs privately on your own computer, keeps every citation pointing at the right page
for life, and never rewrites what you thought at the time.

> **Status:** Phases 1 to 4 are done. The archive, journal, backups, study plan, keyword
> and meaning search, and answers that cite and check every sentence work today from the
> command line. Phase 5 (reflection) is next; a simple app in the browser comes last. See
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
uv run pytest            # no "failed"; tests for extras you skipped say "skipped"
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

### Your own books

`lib add` takes PDF, EPUB and Kindle (MOBI, AZW3) files, the captions of talks and
videos (SRT, WebVTT), and saved web pages (HTML). `lib save URL` keeps a web article as it
is today (`docs/concepts/18-saving-web-articles.md`). E-books have no fixed pages, so they are cut into sections of whole
paragraphs, each labelled with its chapter and, when an EPUB's publisher marked them, the
printed pages: `section 150, in Chapter 6: Making the First Offer, printed pages 134-135`.
Books locked with DRM are refused. See `docs/concepts/16-reading-e-books.md`. A
transcript is cut into parts of about a minute, each with its time:
`part 7, at 12:34-13:40` (`docs/concepts/17-transcripts.md`).

Scanned pages, and pages printed as pictures, have no text to search; the import lists
them. `lib ocr ed_...` reads them with OCR on your machine (`uv sync --extra ocr` once)
into a new rendition, and every passage from them says "read by OCR from an image" so you
check it against the book (`docs/concepts/19-reading-scanned-pages.md`).

Tables lose their columns when a PDF is read as text, so a number can land in the wrong
year. `lib layout ed_...` (`uv sync --extra layout` once; about 2 GB) finds tables and
captioned figures with Docling and makes each one citable on its own: a number shows its
row and column, and "barley 2012" gets the value where they meet. `lib figure ed_...
"Figure 1"` saves one as a picture cut from its page, `lib pin-figure` cites all of it,
and a page that says "as Figure 1 shows" points you to it
(`docs/concepts/20-tables-and-figures.md`).

### Search

```powershell
uv run lib search "ROW_NUMBER()"            # exact spellings first, marked [exact]
uv run lib search "tie breaker" --exact     # only pages with that exact text
uv run lib search "earn money" --side-by-side   # the best page from each book, in columns
```

Each exact hit prints a ready-made `lib pin` command, so a search result becomes a
citation in one step. Every result shows when its source was written, and older sources
say their age, e.g. `(1997, 29 years ago)`. A year with `?` is a guess from the copyright
page; confirm or correct it:

```powershell
uv run lib facts $work                        # title, author, years, who says so, history
uv run lib set $work --title "Window Functions" --published 2019
```

See `docs/concepts/11-dates-and-who-says-so.md`.

Each page is listed once. A match near the end of a page shows how the next page begins,
because the caveat is often there; read that whole page with `lib page ed_... 43`. Pages
whose text looks garbled (a poor scan) are flagged, so check them against the book before
quoting. See `docs/concepts/12-results-you-can-trust.md`.

### Meaning search

Keyword search misses a page that says the same thing in other words. Meaning search runs
a small model on your machine (about 2.4 GB, downloaded once; nothing you search leaves
the computer). It is kept at full precision, so it gives the same results on any computer
(`docs/decisions/0018-full-precision-meaning.md`). A second, smaller model (91 MB) reads
the pages that come just under the closeness cut-off and keeps those that answer your
question (`docs/decisions/0022-rescue-close-pages.md`). When nothing counts, search shows
the closest pages and says they were not close enough:

```powershell
uv sync --extra meaning                     # its optional parts
uv run lib meaning setup                    # download both models and check every file
uv run lib meaning index                    # embed every page; safe to stop and resume
uv run lib meaning status                   # what is downloaded and indexed
uv run lib search "how do I stop overspending"   # now finds pages in other words too
uv run lib search "overspending" --no-meaning    # keywords only, for this search
```

With an NVIDIA GPU, indexing is many times faster. Install the GPU build instead of the
plain one (about 2 GB more, for the CUDA libraries); search itself stays on the CPU:

```powershell
uv sync --extra gpu                         # instead of --extra meaning
uv run lib meaning index                    # uses the GPU when it loads; --device cpu to not
```

Before writing any vector, `lib meaning index` checks that this computer, CPU or GPU,
reproduces the model's reference vector, and stops if it does not. That is what keeps a
library's vectors meaning the same thing on every computer it moves to.

Your exact words still come first. A page found only by meaning is labelled "similar
meaning (0.62), none of your words". See `docs/concepts/15-meaning-search.md` for what the
benchmark says, and what was tried and not kept.

### Language models

Answers (Phase 4) are written by a language model, only from quotes in
your library. Ollama on this machine is the default; Claude, ChatGPT, Gemini or any
OpenAI-compatible service work with your own key, and only read records you mark
`cloud_permitted` (`docs/concepts/22-choosing-a-model.md`). The answer benchmark was
measured with Qwen3 4B Instruct, 4-bit (about 2.5 GB), so start there; plain `qwen3:4b`
is the thinking version, which writes its reasoning first and is slower:

```powershell
uv run lib model use ollama qwen3:4b-instruct-2507-q4_K_M   # after: ollama pull qwen3:4b-instruct-2507-q4_K_M
uv run lib model test                            # one sentence, nothing from your library

uv sync --extra anthropic                        # or: openai, gemini
uv run lib model key anthropic                   # saved in Windows Credential Manager
uv run lib model use anthropic claude-opus-5-5
uv run lib model use openai_compatible mistral-large-latest --base-url https://api.mistral.ai/v1
uv run lib model status                          # the model, where text goes, the key's source
```

Every request passes the privacy gate first, and a failure is reported, never retried on
another provider.

Then ask a question. The answer is written only from numbered quotes of your library, and
every sentence is checked: it must cite a quote it was given, and words in quotation marks
must really be in that quote. A sentence that fails is shown marked, never as fact
(`docs/concepts/23-answers-you-can-check.md`):

```powershell
uv run lib ask "how should I negotiate my salary?"
uv run lib privacy ed_... cloud_permitted        # let a cloud model read this edition
```

### Benchmark

Measure search with questions whose answers you know. Pin the quote that answers a
question, then save the question:

```powershell
uv run lib eval add "how do I number rows within a group?" --anchor anc_... --kind question
uv run lib eval add "photosynthesis" --kind abstain     # something your library lacks
uv run lib eval run                     # the dev questions; lists what it missed
uv run lib eval run --split holdout     # numbers only, before you keep a change
uv run lib eval compare                 # the last two runs, and whether the change is luck
```

Try it on the public test set without touching your library:

```powershell
$env:LIFELONG_HOME = "$HOME\LibraryDemo"
Get-ChildItem tests\fixtures\corpus\*.pdf | ForEach-Object { uv run lib add $_.FullName }
uv run lib eval run --tasks tests\fixtures\eval-tasks.jsonl --split all
Remove-Item Env:LIFELONG_HOME
```

See `docs/concepts/09-measuring-search.md` for Hit@k, MRR, abstention and the holdout. Note 14
explains the significance test, and the random-input tests that hunt for bugs.

Measure answers the same way: the same questions, asked of your chosen model through
`lib ask`. Each answer counts as good when it cites a right page and passes every check,
or, for a question your library does not cover, when there is no answer
(`docs/concepts/24-measuring-answers.md`):

```powershell
uv run lib eval answers                           # the dev questions; lists bad answers and why
uv run lib eval answers --provider ollama --model qwen3:8b   # try another model
uv run lib eval compare                           # the last two answer runs, with the paired test
```

A cloud model is asked only after you say yes, because your account pays for it.

To look inside the database without the app, open it read-only in a browser:
`uv run datasette serve "$HOME\LibraryData\archive.sqlite"`.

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
uv run lib prune-backups E:\LifelongBackup  # keep 7 daily, 4 weekly, 12 monthly, 1 a year
```

And an encrypted copy somewhere else, with [restic](https://restic.net)
(`winget install restic.restic`, then `uv sync --extra offsite`):

```powershell
uv run lib offsite init E:\Offsite                      # or sftp:, b2:, rclone:gdrive:...
uv run lib offsite push E:\LifelongBackup E:\Offsite    # after each lib backup
uv run lib offsite drill E:\Offsite                     # restore and check everything
uv run lib offsite prune E:\Offsite                     # the same keep rule, off-site
```

See `docs/concepts/06-backups-you-can-trust.md` for why each step exists.

`lib check` checks the live library and points out files left behind by an import that
crashed; `lib clean` removes those (never a file that is recorded). It also says when
`lib compact` would make the database file smaller: run it once on a library made
before December 2026 (it rewrites the file in one transaction; see
`docs/concepts/21-a-smaller-database.md`).

Your real library lives in `~/LibraryData` (on Windows, `C:\Users\<you>\LibraryData`)
unless you set `LIFELONG_HOME`. It is never committed.

## How it is built

```
src/lifelong/
  migrations/    the schema, one numbered file per change (archive, plan, search, eval)
  db.py          opening SQLite safely (WAL, foreign keys, full sync) and migrations
  blobs.py       content-addressed file store with atomic writes
  parsers/       turn bytes into ordered blocks (PDF: pages; e-books, web: sections; captions: parts)
  archive.py     idempotent, all-or-nothing import of works and editions
  anchors.py     pin and verify exact-quote citations
  backup.py      snapshots, verification, restore and restore drills
  offsite.py     the encrypted off-site copy (restic), with drills and restore
  retention.py   which backups to keep (the same rule as restic's forget)
  fetch.py       lib save: fetch a web page once and keep it as evidence
  ocr.py         lib ocr: read picture-only PDF pages into a new rendition
  layout.py      lib layout: tables and figures as blocks, read with Docling
  regions.py     a table's text, its cells, and the value a question asks for
  figures.py     lib figure: a table or figure cut from its page, with its caption
  plan.py        the study plan: snapshots, links to works, study events
  search.py      keyword search (FTS5 + BM25) with an exact-spelling check
  meaning.py     meaning search: local embeddings, stored once per text, fused by rank
  evaluate.py    the benchmark: known-answer questions, Hit@k, MRR, saved runs
  views.py       plain-text layouts, such as sources side by side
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
| work fact / anchor fact | integer | Who says what about a work (title, years) or a citation (its voice). Append-only. |
| entry privacy | integer | A change to an entry's privacy level. Append-only. |
| deletion | (kind, ID) | A tombstone that hides a record everywhere. |
| question | random ID `qst_` | A benchmark question and the citation that answers it. |
| run | random ID `run_` | One scored benchmark run, with its settings. Immutable. |
| embedding | (model, text SHA-256) | One passage's vector from one model. Disposable; rebuilt by `lib meaning index`. |

## Roadmap

The engine comes first; the experience for everyone comes last, on top of a proven engine.
The hard cases a lifetime library must handle (72 of them, with IDs, tests and
priorities) are tracked in [`docs/edge-cases.md`](docs/edge-cases.md); measured limits
are in [`docs/limits.md`](docs/limits.md). Every phase is tried by sixteen invented people,
each with their own books and way of asking ([`docs/personas.md`](docs/personas.md),
[note 25](docs/concepts/25-testing-with-personas.md)); what still fails them is listed as a
gap in the tests.

1. **Archive and journal** (done): import, cite, write, review, back up, and import the
   study plan.
2. **Search you can check** (in progress):
   * keyword search with exact-spelling checks (done);
   * the benchmark (done), growing to about 100 of your own questions, including cases
     where your sources disagree;
   * bad and locked files (done): plain errors, copy-restricted PDFs, cleanup after a
     crash, a disk-space check, copyright and contents pages ranked last;
   * dates and catalogue facts (done): publication years and age shown in results (T2),
     titles, authors and years you can correct, with their history; next, leading with
     the newer source when one replaces another (T1);
   * whose view a citation is, and privacy on journal entries with one gate before any
     model call (done);
   * results you can trust (done): each page once (C4), the caveat on the next page
     (F1), garbled-scan warnings (F2), model-written journal text labelled (N4);
   * natural questions (done): when no page has every word you typed, filler words are
     dropped and word forms matched, without answering questions the books cannot;
   * the off-site copy (done): the backup folder encrypted with restic, with drills;
   * backup retention (done): 7 daily, 4 weekly, 12 monthly, one a year, local and
     off-site, only after a drill passes;
   * a smaller database and a repeatable scale test (done): meaning vectors in one byte
     per number, passages that point into their page, 16 KB pages, `lib compact`, and
     `scripts/scale_test.py` to measure size and speed the same way every time;
   * e-books (done): EPUB sections of whole paragraphs with chapter titles and printed
     pages; Kindle files (MOBI, AZW3) with chapter titles;
   * video and talk transcripts (done): SRT and WebVTT captions as timed parts, with
     speakers;
   * web articles (done): the page kept as it was saved, the article read from it,
     a changed page saved again as a new edition;
   * scanned pages (done): OCR into a new rendition, marked in every result;
   * tables and figures (done): citable blocks, values by row and column, shown as
     pictures, cited whole, and found from the text that points to them (G2 to G5);
     next, values read off charts, marked as approximate.
3. **Meaning search** (done): local embeddings fused with keyword search; on 217 public
   questions, holdout MRR 0.51 to 0.78 (p = 0.001). Full precision since decision 0018,
   so the same library gives the same results on any computer, checked against a
   reference vector before anything is written. With an NVIDIA GPU, indexing runs 25 times
   faster (`docs/decisions/0019-gpu-and-reference-check.md`). A small reranker rescues
   pages just under the closeness cut-off; everyday questions on the public books found
   their page more often (dev 0.82 to 0.86, p = 0.008), with no more false finds
   (`docs/decisions/0022-rescue-close-pages.md`).
4. **Answers with evidence** (done: one way to call any model, with the privacy gate
   first; `lib ask` with every sentence's citation checked; and the answer benchmark,
   which measured new answer rules: Qwen3 4B on the public dev questions, 0.66 to 0.76,
   p = 0.04, no change on real books, `docs/decisions/0021-answer-rules-measured.md`):
   a model answers only from retrieved evidence, every sentence
   names its source, and the app verifies each citation. When sources disagree, the answer
   names why and shows each position side by side, never averaged
   (`docs/decisions/0008-show-disagreement.md`). It says plainly when your library does
   not cover a question, and on crisis topics it shows help first, in search too. A
   number the cited page doesn't give (a dose worked out for a child) is marked, and a
   name spelled almost like one in your library ("zavorin" for Tavorin) is pointed out
   (`docs/decisions/0024-safer-answers.md`). A sentence from a source 10 or more years
   old shows its year beside the citation (`docs/decisions/0025-old-advice-shows-its-year.md`).
   Runs on Ollama by
   default; Claude, ChatGPT, Gemini or any OpenAI-compatible service with your own key,
   only for records you allow (`docs/decisions/0010-model-providers.md`).
5. **Reflection:** decision reviews, spaced re-reading, and a read-only "council" of roles.
6. **For everyone** (last): life questions as first-class records (problem, evidence,
   viewpoint, decision, review); a local browser app with a one-click Windows install; a
   generic reading-list import; and a demo library of public-domain books.

## Built with AI, honestly

This codebase is written with Claude (Anthropic) as a pair programmer. The owner sets the
product goals, makes the design choices recorded in `docs/decisions`, reviews every pull
request, and studies the concept notes in `docs/concepts`. Nothing is merged without that
review.

## Privacy

Everything runs on your machine. Your text never leaves it unless you choose a cloud model,
and then only records you marked `cloud_permitted`. Personal files,
patient records, employer-confidential material and secrets must never be committed; the
test fixtures are invented.

Journal entries are `private` by default: a model on this machine may read them later, a
cloud model never. Mark health, money or grief notes `sensitive` so no model reads them,
or open one up deliberately:

```powershell
uv run lib believe "My blood pressure is high" --privacy sensitive
uv run lib privacy ent_... cloud_permitted       # recorded with its date; never silent
```

Every future model call must pass one gate that refuses the whole request if any item is
not allowed (`docs/decisions/0009-privacy-gate.md`). Citations can also say whose view
they are, so a view a book argues against is never quoted as its advice:
`lib pin ... --voice opposing`, or later `lib voice anc_... author`
(`docs/concepts/13-voice-and-privacy.md`).
