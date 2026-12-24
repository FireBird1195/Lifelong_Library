# 0014. OCR as a new rendition

## Context

Some PDF pages are pictures: a scanned book has no text layer at all, and many bought
e-books print their covers, chapter openers and advertisement pages as images. Import
has always listed these pages (`no text on pages ...`) and left them unsearchable
(edge case F2, `docs/limits.md`). Reading them needs optical character recognition.

## Options

1. **Tesseract** (Apache 2.0). Good, but it is a separate program the owner would install
   on Windows, with a path to configure.
2. **Docling or a vision language model.** Strong on layout and tables, but large
   (PyTorch, gigabytes of models) and slow on a laptop CPU.
3. **RapidOCR** (Apache 2.0): PaddleOCR's detection and recognition models on ONNX
   Runtime, which meaning search already uses. A pip install; the models ship inside the
   package (about 15 MB). Chosen.
4. OCR every page at import. Simpler to describe, but slow for no gain on pages that
   already have a text layer, and the text layer is better than OCR wherever it exists.

## Decision

* OCR is an optional extra (`uv sync --extra ocr`: `rapidocr-onnxruntime`, `pypdfium2`
  to draw each page) and an explicit command, `lib ocr EDITION [--pages ...]`. By default
  it reads only the pages the current rendition has no text on.
* Pages are drawn at 2 pixels per PDF point (about 144 dpi). Boxes are joined into lines
  top to bottom, left to right; boxes the engine is less than 0.6 sure of are dropped,
  not guessed.
* The result is a **new rendition** of the same edition, made from the old one with the
  read pages filled in. It is parser `pypdf+ocr`; its options record the engine and
  version, the scale and the pages; its report records each page's mean confidence and
  moves the pages out of `pages_without_text`. It becomes the active rendition, so search
  moves to it. The original file and the earlier rendition are untouched, and citations
  made on the earlier rendition still resolve there.
* Every passage from an OCR page is marked `read by OCR from an image`, in results, the
  side-by-side view, `lib pin`, `lib open` and `lib page`: check the quote, and especially
  numbers, against the book.
* If OCR reads nothing new, no rendition is written.

## Consequences

* Measured on three bought PDFs (private), 47 picture pages became searchable in about
  one second a page on a laptop CPU; 29 pages were truly images and stay empty. The
  private benchmark (61 questions) and the public one are unchanged in every question but
  one, where a chapter opener now also matches an exact phrase. Mean confidence 0.86 to
  0.98; the lowest pages are decorative advertisement pages.
* The recognition model sometimes runs words together, mostly on widely spaced capitals
  (about 2% of OCR words, against 0.3% of text-layer words). Keyword search misses those
  words; meaning search usually still finds the passage.
* A scanned book with hundreds of pages takes minutes; the command shows progress.

## Revisit if

Tables or figures need their structure (Docling, or a vision model on the GPU), a page
is mostly handwriting, or a better small OCR model appears. The same rule applies: a
better reader makes another rendition from the same kept bytes.
