# 0003. Page blocks first

* **Status:** accepted
* **Date:** 2026-12-20

## Context

Citations point into blocks. Blocks could be pages, paragraphs, or fixed-size chunks.
PDF text extraction is imperfect, and paragraph detection even more so.

## Decision

The first parser (pypdf) makes one block per PDF page. Finer blocks come later as a new
rendition from a better parser (Docling for hard layouts), without touching existing
citations.

## Why

* Pages are how people already cite ("page 42"), and every PDF has them.
* A quote inside one page is easy to verify by eye in any PDF viewer (`#page=N`).
* Fixed-size chunks are a *search* concern. They belong in the disposable index built in
  Phase 2, not in the permanent evidence layer.

## Consequences

* A quote that crosses a page break cannot be pinned yet; pin the part on one page.
* Search in Phase 2 will split pages into smaller passages for ranking, but every result
  maps back to a page block and offsets.

## Revisit if

The benchmark in Phase 2 shows page-level evidence makes answers measurably worse.
