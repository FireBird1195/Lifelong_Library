# 19. Reading scanned pages (OCR)

## The idea

A PDF page is either **text** or a **picture of text**. A PDF made from a word processor
keeps the letters themselves, so the library can read them exactly. A scanned book is
only photographs of pages, and many bought e-books print their cover and chapter openers
as images. To a computer those pages are just coloured dots: there is nothing to search.

Optical character recognition (OCR) turns the dots back into letters. It is a guess, a
good one, and the library treats it as one.

```powershell
uv sync --extra ocr                 # once: about 120 MB, no GPU needed
uv run lib add "Old Scanned Book.pdf"
#   partial  Old Scanned Book.pdf: 240 pages, edition ed_... (no text on pages 1-240;
#            to read them as images: lib ocr ed_...)
uv run lib ocr ed_...               # reads the pages with no text
uv run lib ocr ed_... --pages 20,21 # or just these
```

## How it works

For each page with no text, `ocr.py`:

1. **Draws the page as an image** with pypdfium2 (the PDF engine inside Chrome), at
   about 144 dots per inch, enough for book text.
2. **Finds the lines of text** in the image and **reads each one** with RapidOCR, two
   small neural networks that run on ONNX Runtime, the same engine as meaning search
   (note 15). Each line comes back with the words and a **confidence** from 0 to 1.
3. **Puts the lines in reading order**, top to bottom and left to right, and **drops lines
   the engine is unsure of** (below 0.6) rather than guessing.

## A new rendition, not an edit

The library never changes evidence (note 02). OCR does not touch the PDF or its earlier
rendition. It makes a **new rendition** of the same edition: the same pages, with the
picture pages filled in. The rendition records how it was made: the engine and its
version, the scale, which pages were read, and each page's confidence. Search moves to
the new rendition; a citation made before still opens on the old one, unchanged.

If a better OCR engine appears in ten years, it reads the same kept bytes and makes
another rendition. Nothing has to be imported again.

## Marked, every time

OCR text can be wrong in ways that look right: `1,000` read as `1,600`, `rn` read as
`m`. So every passage from an OCR page says **"read by OCR from an image"** in search
results, in the side-by-side view, and when you pin, open or read the page. Check the
quote, and especially any number, against the book before you rely on it.

## What it cannot do

* **Pictures stay pictures.** A page that is only a photo or a diagram has no text to
  find; `lib ocr` lists those pages as still empty.
* **Words can run together**, mostly in lines of widely spaced capital letters
  ("THEQUIETGARDEN"). Keyword search misses those words; meaning search usually still finds
  the passage.
* **Tables and figures** come out as lines of text, without their structure. That is a
  later step.
* It is not fast: about a second a page on a laptop CPU. A 300-page scan takes a few
  minutes, and shows its progress.

## Check yourself

1. Why does OCR make a new rendition instead of replacing the text of the old one?
2. A search result says "read by OCR from an image" and quotes a price. What do you do
   before citing it?
3. `lib ocr` reports "no text found on: 5, 7". Is that a failure?

<details><summary>Answers</summary>

1. Evidence never changes. The old rendition is what earlier citations were made on, and
   it records exactly what the file's own text layer said. The new rendition records how
   its text was made, so it can be replaced by a better reader later without losing
   anything.
2. Open the page in the book (or the PDF itself) and check the number. OCR confuses
   similar shapes, and a wrong digit still looks like a real price.
3. No. Those pages are images with no words in them (a photo, a decorative page). The
   library says so instead of inventing text.

</details>
