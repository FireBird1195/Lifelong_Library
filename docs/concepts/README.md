# Concept notes

Read these alongside the code. Each note explains one idea in plain words, points at the
exact files that use it, lists the choices you own, and ends with three questions. Try to
answer them before opening the answers.

| # | Note | Read with |
| --- | --- | --- |
| 01 | [Environments and tests](01-environments-and-tests.md) | `pyproject.toml`, `tests/` |
| 02 | [Data model and identity](02-data-model-and-identity.md) | `migrations/0001_archive.sql`, `ids.py` |
| 03 | [Idempotency and transactions](03-idempotency-and-transactions.md) | `archive.py`, `blobs.py`, `db.py` |
| 04 | [Durable citations](04-durable-citations.md) | `anchors.py` |
| 05 | [The append-only journal](05-append-only-journal.md) | `journal.py`, `clock.py` |
| 06 | [Backups you can trust](06-backups-you-can-trust.md) | `backup.py` |
| 07 | [Plan versus evidence](07-plan-versus-evidence.md) | `plan.py`, `migrations/0002_plan.sql` |
| 08 | [Keyword search you can check](08-keyword-search-you-can-check.md) | `search.py`, `migrations/0003_search.sql` |
| 09 | [Measuring search](09-measuring-search.md) | `evaluate.py`, `migrations/0004_eval.sql` |
| 10 | [Failing safely on bad files](10-failing-safely.md) | `parsers/pdf.py`, `archive.py`, `tests/test_import_hardening.py` |
| 11 | [Dates, and who says so](11-dates-and-who-says-so.md) | `catalogue.py`, `migrations/0006_catalogue.sql` |
| 12 | [Results you can trust](12-results-you-can-trust.md) | `search.py`, `quality.py`, `tests/test_results.py` |
| 13 | [Whose view, and who may read it](13-voice-and-privacy.md) | `voices.py`, `privacy.py`, `migrations/0008_voice_and_privacy.sql` |
| 14 | [Tests that hunt for bugs, and numbers you can trust](14-tests-that-hunt-and-numbers-you-can-trust.md) | `tests/test_properties.py`, `evaluate.py` |
| 15 | [Meaning search](15-meaning-search.md) | `meaning.py`, `search.py`, `migrations/0009_meaning.sql` |
| 16 | [Reading e-books](16-reading-e-books.md) | `parsers/epub.py`, `parsers/mobi.py`, `search.py` |
| 17 | [Talks and videos: transcripts](17-transcripts.md) | `parsers/captions.py` |
| 18 | [Saving web articles](18-saving-web-articles.md) | `parsers/web.py`, `fetch.py` |
| 19 | [Reading scanned pages (OCR)](19-reading-scanned-pages.md) | `ocr.py`, `quality.py` |
| 20 | [Tables and figures](20-tables-and-figures.md) | `layout.py`, `regions.py`, `migrations/0010_tables_and_figures.sql` |
| 21 | [A smaller database](21-a-smaller-database.md) | `meaning.py`, `db.py`, `migrations/0011_smaller_index.sql`, `scripts/scale_test.py` |
| 22 | [Choosing a model](22-choosing-a-model.md) | `models/`, `migrations/0012_model_choice.sql` |
| 23 | [Answers you can check](23-answers-you-can-check.md) | `answers.py`, `privacy.py`, `migrations/0013_answers.sql` |
| 24 | [Measuring answers](24-measuring-answers.md) | `answer_eval.py`, `migrations/0014_answer_runs.sql` |
| 25 | [Testing with personas](25-testing-with-personas.md) | `docs/personas.md`, `tests/personas/`, `scripts/persona_tests.py` |
