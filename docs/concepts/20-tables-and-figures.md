# 20. Tables and figures

## The idea

Copy a table out of a PDF and paste it into a text editor. You get something like this:

```
Crop 2009 2012 2015
Rye 4,204 8,825 9,961
Barley 1,718 1,308 5,509
```

That one is easy to read. Now make it twelve columns wide, with a header split over two
lines and no ruled lines. Which number is barley in 2012? The text has lost the one thing
a table is for: which row and which column each number belongs to. A library that quotes
the wrong column is worse than one that says nothing.

## Reading the layout

`lib layout` gives the job to **Docling**, which looks at each page the way you do:

1. A **layout model** finds the regions of the page: paragraphs, headings, tables,
   pictures, captions.
2. A **table-structure model** (TableFormer) works out each table's rows and columns,
   including which rows are headers.
3. The text of each cell comes from the PDF's own text layer, so numbers are exact, not
   guessed by OCR.

```powershell
uv sync --extra layout              # once: about 2 GB (PyTorch and models)
uv run lib layout ed_...            # find the tables and figures in this edition
uv run lib search "barley 2012"
#   1. Field Notes, Table 1 on file page 5 (printed 3)  [words only, ...]
#      Table 1. Harvest in tonnes by crop and year ...
#      in Table 1: Barley, 2012 = 1,308
```

## Tables and figures are blocks

Each table and each captioned figure becomes a **block** of its own, placed after the
page it is on, in a **new rendition** (as OCR does, note 19). The page's own text and
every earlier citation are untouched.

* A table block's text is its caption, then one line per row: `Rye | 4,204 | 8,825`. It
  also keeps the cells and how many rows are headers, so the library can say where any
  number sits.
* A figure block's text is its caption and the words inside it (axis labels, legend), so
  "water used per hectare" finds the chart. Pictures **without a caption** are left out:
  a cover or a photo is not evidence.
* Each block records its **region**, where on the page it is, for showing and citing it
  later.

## Asking a table a question

Two things happen when a search result is a table:

* If you typed a **number** that is in it, the result names its row and column:
  `row Rye, column 2012`.
* If your question **names a row and a column** ("how much rye in 2012?"), the result
  gives the value where they meet: `Rye, 2012 = 8,825`. If more than one cell fits, it
  gives none, rather than a confident wrong number.

A table that runs over a page break gets its headers again on the second page, so the
rows there can be read too.

## What it cannot do yet

* **Values on charts.** The chart is found by its caption and labels; reading a bar's
  height is a later step, and such a value will always be marked as approximate.
* **Showing the figure.** Results show the caption, not the picture.
* After a page break, rows of a table **without ruled lines** are sometimes missed.
* It is slow on a laptop CPU (about 2 seconds a page) and fast on a GPU.

## Check yourself

1. Why does the library keep a table's cells, not just its text?
2. You ask "barley 2015" and the result shows no value, only the table. Why might that
   be the right behaviour?
3. Why are pictures without captions left out?

<details><summary>Answers</summary>

1. The text can say which numbers are in the table but not which row and column each
   belongs to. The cells and header rows let the library name a number's row and
   column, and find the value where a row and a column meet.
2. Either no cell fits both words, or more than one does (two tables, or a header that
   repeats). Giving one of them would be a guess presented as a fact.
3. A cover, a photo or an ornament says nothing you could cite, and showing it next to
   real evidence would only add noise (edge case G2).

</details>
