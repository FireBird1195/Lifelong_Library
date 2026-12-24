# 0015. Tables and figures as blocks, read with Docling

## Context

Text extraction reads a table as a run of numbers. The columns are lost, so a number can
attach to the wrong year (edge case G5), and a chart is invisible to search (G1). The
books in the library so far have no tables or charts, but papers, textbooks and reports
do, and the edge-case map marks these P1.

## Options

Measured on six invented books (18 tables, half with ruled lines and half without, and
18 captioned bar charts), with the cells known:

| Reader | Table cells read right | Figures | Size | Speed (CPU) |
| --- | --- | --- | --- | --- |
| pdfplumber (MIT) | 62% (ruled 90%, without lines 6%) | none | small | 1.4 s for all six |
| Docling (MIT; models Apache 2.0 and CDLA-Permissive 2.0) | 95% (ruled 95%, without lines 95%) | 18 of 18, with captions | about 2 GB with PyTorch, 500 MB of models | about 2 s a page |

PyMuPDF's table finder is AGPL and was not considered. Camelot needs Ghostscript.

## Decision

* Docling, as an optional extra (`uv sync --extra layout`) and an explicit command,
  `lib layout EDITION`. It is not installed by default, and nothing else imports it.
  Docling's own OCR is off: `lib ocr` does that.
* The result is a **new rendition**: every block of the current one unchanged, plus a
  block of kind `table` or `figure` after the page it is on. Blocks gain two columns,
  `region` (where on the page, in PDF points from the top left) and `detail` (label,
  caption, and for a table its cells and header rows). SQLite cannot change a CHECK
  constraint in place, so migration 0010 rebuilds the block table with SQLite's
  documented procedure: foreign keys off for that file only, every row copied, every
  reference checked before it commits.
* A table's text is its caption and one line per row, cells joined by " | ". A number
  you search for is named by its row and column; a question that names a row and a
  column ("rye 2012") gets the one value where they meet, and none if more than one
  cell fits. A table that runs over a page break gets its headers and label on the next
  page.
* A figure's text is its caption and the words printed inside it. Pictures without a
  caption (covers, photos, ornaments) are left out.
* A matching table or figure is listed just before its own page, whose text holds the
  same numbers with the columns run together.
* The same Docling version never reads the same edition twice; a newer one replaces the
  tables instead of adding to them.

## Consequences

* On the six invented books, questions naming a row and a column ("Rye 2012") got the
  right value in the top three results for 261 of 314 cells, against none before. Of
  the 53 misses, 35 are questions that more than one of the six books answers (they share
  crop names and years), 16 are rows of a table without lines that Docling did not find
  after a page break, and 2 are misread values.
* The public benchmark is unchanged (it has no tables).
* CI does not install Docling (about 2 GB). Its adapter is tested by `test_layout.py`
  where it is installed; everything after it is tested everywhere with a stand-in.
* Easy to remove: delete `layout.py` and the extra. Table and figure blocks already made
  stay valid evidence, searched like any other block.

## Revisit if

Questions need values read off charts (G7), figures need showing cropped (G2) or citing
by region (G3), or a smaller reader matches Docling's accuracy.
