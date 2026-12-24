# 0011. E-books are cut into sections of whole paragraphs, labelled with chapter and printed page

* **Status:** accepted
* **Date:** 2026-12-24

## Context

Most bought books arrive as EPUB (and Kindle files), not PDF. An e-book has no pages: the
reader app lays the text out differently on every screen. Citations, search results and
the benchmark all need a stable place to point to, and people still talk about "page 134".

## Options

1. **One block per chapter.** Stable, but a chapter is 20 to 60 pages; a result or a
   citation that says "chapter 6" is too coarse to check.
2. **One block per paragraph.** Precise, but many paragraphs are one sentence: results
   become fragments, and meaning search does worse on very short texts.
3. **Sections:** runs of whole paragraphs, about one printed page long (1,800 characters),
   never crossing a chapter, numbered in reading order.

## Decision

Option 3, stored in the existing `block` table without a schema change:

* `kind = 'paragraph'` (flowing text with no fixed pages), `file_page` = the section number,
  `printed_label` = the chapter title from the book's own table of contents, plus the
  printed pages the section covers when the publisher marked them (`epub:type="pagebreak"`
  or `role="doc-pagebreak"`, present in most publishers' EPUBs).
* Results and citations read "section 150, in Chapter 6: Making the First Offer, printed
  pages 134-135". `lib page`, `lib pin` and the benchmark take the section number.
* DRM-locked books are refused with a plain message. Obfuscated fonts are not DRM and are
  fine. Each file inside the book and the book as a whole are size-capped, and XML entity
  declarations are refused, so a hostile file cannot exhaust memory.
* The parser uses only the standard library (`zipfile`, `html.parser`, `xml.etree`).
* Kindle books (MOBI, AZW3) follow the same rule. Their text is PalmDOC-compressed HTML,
  so `parsers/mobi.py` carries its own decompressor (about 30 lines, tested against a
  test-side compressor and random bytes) rather than a dependency: the common Python
  MOBI packages are GPL, which this project avoids until its licence is chosen. Kindle
  files carry no printed pages (those live in a separate `.apnx` file), and their table
  of contents is a binary index, so chapters are named by their first heading. HUFF/CDIC
  compression (rare, old) is refused with a suggestion to convert with Calibre.

## Consequences

* Sections differ from the printed page boundaries; the printed-page range says where to
  look in the paper book. Printed pages come from the publisher's marks, which some
  e-books lack; then only the chapter is shown.
* A quote cannot span two sections, just as it cannot span two PDF pages.
* Changing `SECTION_CHARS` later creates a new rendition; old citations keep pointing at
  the sections they were made on.

## Revisit if

Readers need a quote's exact printed page rather than the section's range (the page marks
already give the offsets to compute it), or a format arrives whose natural unit is not a
paragraph (subtitles have cues; those get `kind = 'cue'`).
