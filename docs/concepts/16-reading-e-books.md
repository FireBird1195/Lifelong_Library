# 16. Reading e-books: no pages, so sections

## The idea

A PDF has pages, so a citation can say "file page 43". An EPUB has none: the same book is
40 screens on a phone and 15 on a tablet. What stays fixed is the order of chapters and
paragraphs. So the library cuts each chapter into **sections**: whole paragraphs, about a
printed page long, numbered in reading order.

## How an EPUB is put together

An EPUB is a zip file of web pages plus three lists:

1. `META-INF/container.xml` says where the book's description (the OPF file) is.
2. The OPF file has the **manifest** (every file in the book) and the **spine** (the
   reading order).
3. The **table of contents** (`nav.xhtml` in EPUB 3, `toc.ncx` in EPUB 2) names the
   chapters.

`parsers/epub.py` reads those lists, follows the spine, turns each chapter's HTML into
paragraphs, and groups the paragraphs into sections. The table of contents gives each
section its chapter title. A chapter split over several files keeps its title.

## Printed pages

Publishers usually mark where each page of the paper book begins:
`<span epub:type="pagebreak" title="134"/>`. The parser notes where every mark falls, so a
section knows the printed pages it covers:

```
section 150, in Chapter 6: Making the First Offer, printed pages 134-135
```

So a quote found in the e-book can be cited by the page of the paper book.

## Reading safely

A zip file can be built to unpack to gigabytes, and XML can define entities that expand
without end. The parser reads only the files the book lists, refuses any file over 20 MB
or a book over 200 MB of text, and refuses XML that declares entities (no real book
needs them). A book locked with DRM is refused with a plain message, the same way a PDF
that needs a password is.

## Kindle books (MOBI and AZW3)

A Kindle file is a different shape of the same thing. It is a small database of
numbered **records**: record 0 describes the book (title, author, how the text is
packed), and the next records hold the book's HTML, 4 KB at a time, each squeezed with
**PalmDOC** compression. PalmDOC is a tiny scheme, readable in about 30 lines:

| Byte | Means |
| --- | --- |
| `0x00`, `0x09`-`0x7f` | itself |
| `0x01`-`0x08` | copy the next 1 to 8 bytes as they are |
| `0xc0`-`0xff` | a space, then this byte with its top bit cleared (a letter) |
| `0x80`-`0xbf` + one more byte | repeat 3 to 10 bytes from up to 2,047 bytes back |

`parsers/mobi.py` unpacks the records, removes the few extra bytes some books add after
each record, and then reads the HTML the same way as an EPUB chapter: whole paragraphs,
grouped into sections. Chapters are where the book breaks its pages
(`<mbp:pagebreak/>`), or, in the newer AZW3 format, where each file of the book begins.
AZW3 also keeps its style sheets after the text; a small table (the FDST record) says
where the text ends, so styles are never read as words.

What a Kindle book does not have:

* **Printed pages.** Amazon keeps them in a separate file (`.apnx`), so Kindle sections
  show their chapter only.
* **A readable table of contents.** It sits in a binary index; the parser names chapters
  by their first heading instead, joining "Chapter 1" to the title line after it:
  `Chapter 1: Soil`.

Books locked with DRM are refused, as with EPUB. A few old books use a second scheme
(HUFF/CDIC) that is not supported yet; the message suggests converting the book to EPUB
with Calibre (free) first.

## Index pages rank last

Testing on real books showed a problem PDFs had hidden: a book's index lists every term
("salary negotiation, 134"), so it matched a salary question better than the page that
teaches it. Pages where most lines end in page numbers (index, endnotes) now rank after
the real text, like copyright and contents pages already did. They are never hidden
from search, but `lib ask` leaves them out of the quotes it sends a model.

A table's rows end in numbers too ("Barley: 140, 165, 190"), and the persona tests found
a seed-rate table marked as a contents page, so `lib ask` never answered from it. A page
with a table or figure caption ("Table 4. Seed rate") is now never taken for one, nor is
a line that names its row before a colon and has only numbers after it. A list of tables
("Table 1. Seed rates ..... 14") still counts as contents. On the bought books, the same
78 pages are marked as before. The index version is now `lines-v6`, so an existing
library marks its pages again on the next `lib index`, which takes seconds and keeps every
meaning vector (they are stored by the text's hash).

## Check yourself

1. Why not make each paragraph its own block?
2. An e-book has no page marks. What does a result show, and what does that mean for
   citing it?
3. Why does a quote that runs across two sections fail to pin?
4. Why does the Kindle reader need its own decompressor, when an EPUB is just a zip?

<details><summary>Answers</summary>

1. Many paragraphs are a single sentence. Results would be fragments, and meaning search
   works less well on very short texts. A section of whole paragraphs reads like a page.
2. "section 42, in Chapter 3": the chapter, but no printed page. Cite the section and
   chapter, or find the passage in the paper book by its words.
3. A citation is an exact quote inside one block, so it can always be checked against
   that block alone. Pin the part in one section, or two citations.
4. A zip uses standard compression that Python reads out of the box. Kindle books use
   PalmDOC, which no standard library has; it is small enough to write and test here,
   instead of adding a dependency whose licence the project would have to carry.
</details>
