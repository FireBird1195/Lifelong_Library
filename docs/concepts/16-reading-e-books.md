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

## Index pages rank last

Testing on real books showed a problem PDFs had hidden: a book's index lists every term
("salary negotiation, 134"), so it matched a salary question better than the page that
teaches it. Pages where most lines end in page numbers (index, endnotes) now rank after
the real text, like copyright and contents pages already did. They are never hidden.

## Check yourself

1. Why not make each paragraph its own block?
2. An e-book has no page marks. What does a result show, and what does that mean for
   citing it?
3. Why does a quote that runs across two sections fail to pin?

<details><summary>Answers</summary>

1. Many paragraphs are a single sentence. Results would be fragments, and meaning search
   works less well on very short texts. A section of whole paragraphs reads like a page.
2. "section 42, in Chapter 3": the chapter, but no printed page. Cite the section and
   chapter, or find the passage in the paper book by its words.
3. A citation is an exact quote inside one block, so it can always be checked against
   that block alone. Pin the part in one section, or two citations.
</details>
