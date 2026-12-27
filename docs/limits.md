# Limits and edge cases

What the library does with large collections and with bad files, as **tested**, not as
hoped. Each row says what happened in a probe run on 2026-12-20 (Linux, 4 CPU cores; the size tables on 2026-12-25) or
what a test now checks, and what is planned where the behaviour is not good enough yet. When a fix lands, its row
changes and a test keeps it true.

## Bad and unusual files

| Case | What happens today | Verdict | Plan |
| --- | --- | --- | --- |
| Same file imported twice, or renamed | Second import says `reused`; still one work | good | |
| Scanned pages (images, no text) | Imported, marked `no_text` with the page numbers; `lib ocr` reads them into a new rendition, marked "read by OCR" | done (optional extra) | Tables and figures keep no structure; words in spaced capitals can run together |
| Tables and charts in PDFs | `lib layout` (Docling, optional, about 2 GB) makes them blocks; values cited by row and column | done (optional extra) | About 2 s a page on CPU; rows of a table without lines can be missed after a page break; chart values are not read |
| File names with spaces, accents, Hindi, `.PDF` | Imported normally | good | |
| Missing file | Clear error, nothing stored | good | |
| Disk full while copying the file | Checked first: refused with a plain message if free space is under twice the file size plus 50 MB; a full disk mid-copy is still a clean error | good | |
| Disk full while writing the database | Clean error; database intact; retry after freeing space works | good | |
| Laptop crash or killed process mid-import (tested at 4 moments) | Database always intact; retry imports normally | good | |
| Three imports at the same time | All three succeed | good | |
| 1,500-page PDF (1.1 MB) | 3.8 s, 70 MB of memory | good | |
| Corrupt or truncated PDF, empty file, not really a PDF | Refused with a plain "could not read" message; nothing stored | good (fixed) | |
| PDF that needs a password to open | Refused with a clear message; nothing stored | good | |
| PDF that opens **without** a password but has copy/print restrictions (common for bought e-books) | Opened normally, as PDF readers do; the import says so | good (fixed) | |
| AES-encrypted PDF | Opened if it needs no password (the `cryptography` package is now included) | good (fixed) | |
| An import that fails after copying the file | The copy is removed at once. After a crash, `lib check` reports leftover files and `lib clean` removes them (only files nothing refers to, and at least an hour old) | good (fixed) | |
| One unreadable page in an otherwise good PDF | That page is recorded as empty and listed in the import report; the rest of the book imports | good | |
| Copyright and contents pages (they match many searches, say little) | Recognised narrowly and ranked after the real text; still searchable, never hidden. Tables with a caption or "row: numbers" lines are not taken for contents pages | good | |
| A single very large scanned PDF (gigabytes) | pypdf reads the whole file into memory | untested | Test at 1 GB+ before the OCR step |

## Size

Measured with `scripts/scale_test.py` (run it yourself: the same seed builds the same
library), on 2026-12-25: invented books of 300 pages, about 2,000 characters of text per
page, words drawn with a realistic frequency curve. Search times are medians of five runs.

| Books | Pages | Text | Database | Page text | Passages | Keyword index | Index build | Typical search | Slowest search |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 3,000 | 6 MB | 15 MB | 7 MB | 4 MB | 3 MB | 1.7 s | 2 ms | 38 ms |
| 100 | 30,000 | 60 MB | 137 MB | 72 MB | 39 MB | 24 MB | 17 s | 13 ms | 210 ms |
| 1,000 | 300,000 | 600 MB | 1.35 GB | 720 MB | 390 MB | 234 MB | 196 s | 50 ms | 2.2 s |

"Typical" is the middle of eight kinds of query (rare and common words, phrases,
`ROW_NUMBER()`, a word that is not there); "slowest" is a word that is in nearly every
passage.

Before decision 0017 (the same probe, the same code otherwise): 27 MB, 265 MB and 2.6 GB
for 10, 100 and 1,000 books, and 931 MB instead of 325 MB for 100 books with meaning
vectors. Benchmark scores were identical before and after, and search speed was the same
within the noise between runs.

What this means:

* **Terabytes of files are fine; pages of text are what count.** Original files live as
  plain files named by their hash, so their total size is limited only by the disk. A
  terabyte of video yields little text; a terabyte of text-heavy PDFs could be 30 million
  pages, far beyond what was tested.
* **The database is about 2.3 times the size of the text** (4.4 before), and 5.4 times
  with meaning vectors (15.5 before). What is left: page text takes 1.2 times its size;
  passages, most of it two indexes, about 0.65; the keyword index about 0.4. Storing the
  passage text hashes as bytes instead of 64 hex characters would save about a sixth.
* **A library made before December 2026 shrinks only after `lib compact`.** The new
  layout frees space inside the file, but only rewriting the file returns it to the disk
  and moves it to 16 KB pages. A copy of the real-books test library went from 50 MB to
  17 MB. It needs free space of about twice the database while it runs.
* **Search time grows in step with the library.** Ranking looks at every passage that
  contains the words, so a word on nearly every page is slow: about 2 seconds at 1,000
  books. That is fine for a personal library and not for 30 million pages. Fixes, in
  order of cost: skip very common words, search in shards, or move to an engine that
  stops early (Tantivy).
* **Building the index is slower than it was** (196 s for 1,000 books; 33 s in the first
  probe), because each page is now checked for front matter and garbled text and each
  passage is hashed for meaning search. It runs once per new book, so it is not urgent.
* **Backups copy the whole database every time.** Files are copied once and shared, but
  each snapshot holds a full copy of the database, now half the size it was. `lib
  prune-backups` keeps 7 daily, 4 weekly, 12 monthly and one a year (about two dozen
  after two years), after a drill passes.
* **Checking every file takes as long as reading the disk.** Hashing runs at about 1.2 GB/s
  on this machine, so an external drive (100 to 200 MB/s) is the limit: about 1.5 to 3
  hours per terabyte. A rotating partial check is planned for large libraries.

## Meaning search at scale

Each passage stores 1,024 numbers of one byte each (1 KB; decision 0017). Measured with
`scripts/scale_test.py --vectors`, one search comparing the question with every vector:

| Books | Passages | Vectors | Every vector compared |
| ---: | ---: | ---: | ---: |
| 10 | 15,000 | 19 MB | 27 ms |
| 100 | 149,000 | 188 MB | 270 ms |

A full 300-page book makes about 1,500 passages, so meaning search adds about a quarter
of a second per 100 books on this machine. That is acceptable now. Faster methods that
skip vectors lose real answers (on random vectors, comparing bits first found only 3 of
the right 10), so they wait until the benchmark shows how much they lose on real text.

**Embedding is the slow part, and it happens once.** With the full-precision model
(decision 0018), measured at about 0.29 s per passage of real book text on a 4-core CPU
(0.13 s with the 8-bit model it replaced): a 300-page book takes about 7 minutes, and 100
books about 12 hours. With an NVIDIA GPU (`uv sync --extra gpu`) the same model runs 8 passages at a time:
138 passages a second on an RTX 4050 laptop GPU, 25 times that laptop's CPU (5.5), with the
same vectors (decision 0019). Searching stays on the CPU, about 120 ms per search on that
laptop. Indexing can stop and resume, and runs only for new text.

**Pages just under the cut-off** are read by a small reranker, about 0.1 s more per search
on a 4-core CPU (decision 0022). It goes by shared words more than by meaning: a right page
worded very differently from your question can still be missed, and once it kept a wrong
page that shared a word ("invested"). On the owner's books the misses that remain are
pages ranked just below the six that `lib ask` reads; the rescue does not reach those.

## Answers

`lib ask` is only as good as the pages search finds and the model that writes. Measured
with `lib eval answers` (`docs/concepts/24-measuring-answers.md`), Qwen3 4B on the public
dev questions gives a good, fully checked answer 76% of the time; on 8 of 58 covered
questions search found no page, so no model could answer. A small local model on a
4-core CPU takes about 5 seconds for a typical answer from short pages, and about 85
seconds from the long pages of real books. On real books, the right page was among the 6
quotes for only 58% of questions, so search is the first thing to improve. The checks
catch a sentence without a source, misquoted words and numbers that are not in the cited
page, not a sentence that cites the right quote and says something it doesn't in words:
check the source before you rely on it. The note about names spelled almost the same
(note 23) only compares your words with the pages that were sent; a different medicine
with a very different name is not caught.

"How do I stop overspending?" finds nothing in the public books, where one page advises
keeping a fixed share of every payment: the closest page scores 0.41, below the 0.50
floor that keeps unrelated questions empty (decision 0020).

The wider list of hard cases over a lifetime (conflicting sources, outdated advice, charts,
sensitive topics) is in [`edge-cases.md`](edge-cases.md).
