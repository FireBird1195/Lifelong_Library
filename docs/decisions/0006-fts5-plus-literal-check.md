# 0006. Keyword search = FTS5 token search + a literal spelling check

* **Status:** accepted
* **Date:** 2026-12-20

## Context

The library holds technical books where exact spellings matter (`ROW_NUMBER()`,
`O(n log n)`, function names) and everyday text where loose recall matters. Search must
run locally on a laptop, need no server, and map every result back to a citable page.

## Options

1. **FTS5 alone:** fast and built into SQLite, but its tokenizer drops punctuation, so it
   cannot tell `ROW_NUMBER()` from "ROW NUMBER".
2. **FTS5 with the trigram tokenizer:** matches substrings including punctuation, but
   loses word-based BM25 ranking and needs at least 3 characters per term.
3. **External engine (Elasticsearch, Tantivy):** more features, another service to run
   and back up.
4. **FTS5 for candidates + a literal regex check on each candidate.**

## Decision

Option 4. FTS5 (`unicode61 remove_diacritics 2`, BM25) over overlapping line-based
passages finds up to 200 candidates; a case-insensitive, whitespace-tolerant literal match
marks exact hits, which rank first. User text is always quoted before it reaches FTS5.

## Consequences

* A literal spelling that FTS5's token stage misses entirely (for example a query that is
  only punctuation) cannot be found; such queries are refused with a clear message.
* The index is disposable and rebuilt from page blocks; changing the chunker bumps
  `CHUNKER`, and `sync()` re-indexes automatically.
* Phase 3 adds meaning-based search beside this, fused by rank, only if the benchmark
  shows it helps.
