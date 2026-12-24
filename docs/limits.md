# Limits and edge cases

What the library does with large collections and with bad files, as **tested**, not as
hoped. Each row says what happened in a probe run on 2026-12-20 (Linux, 4 CPU cores) or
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
| Copyright and contents pages (they match many searches, say little) | Recognised narrowly and ranked after the real text; still searchable, never hidden | good | |
| A single very large scanned PDF (gigabytes) | pypdf reads the whole file into memory | untested | Test at 1 GB+ before the OCR step |

## Size

Measured with a synthetic library: books of 300 pages, about 2,000 characters of text per
page, words drawn with a realistic frequency curve. Search times are medians of five runs
for nine kinds of query (rare and common words, phrases, `ROW_NUMBER()`, a word that is
not there).

| Pages | Books | Database | Index build | Median search | Slowest search |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3,000 | 10 | 25 MB | 0.2 s | 0.7 ms | 8 ms |
| 30,000 | 100 | 245 MB | 2.5 s | 4.4 ms | 52 ms |
| 300,000 | 1,000 | 2.4 GB | 33 s | 32 ms | 546 ms |
| 1,000,000 | 3,334 | 8.1 GB | 94 s | 116 ms | 1.8 s |

What this means:

* **Terabytes of files are fine; pages of text are what count.** Original files live as
  plain files named by their hash, so their total size is limited only by the disk. A
  terabyte of video yields little text; a terabyte of text-heavy PDFs could be 30 million
  pages, far beyond what was tested.
* **Search time grows in step with the library.** Ranking looks at every passage that
  contains the words, so the slowest searches (very common words) grow linearly: about
  half a second at 1,000 books and 1.8 seconds at 3,334 books. That is fine for a personal library and not for 30
  million pages. Fixes, in order of cost: skip very common words, search in shards, or
  move to an engine that stops early (Tantivy). The benchmark's latency numbers will show
  when it is needed.
* **The database is 4 times the size of the text.** Measured: page text uses 2 times its
  size, because a 2,000-character page fills most of a 4 KB database page and the rest
  is wasted; passages store a second copy of the text; the index adds the rest. Larger
  database pages and passages that point into the page text instead of copying it should
  bring this to under 2 times.
* **Backups copy the whole database every time.** Files are copied once and shared, but at
  2.4 GB of database each snapshot is 2.4 GB. `lib prune-backups` keeps 7 daily, 4 weekly,
  12 monthly and one a year (about two dozen after two years), after a drill passes.
* **Checking every file takes as long as reading the disk.** Hashing runs at about 1.2 GB/s
  on this machine, so an external drive (100 to 200 MB/s) is the limit: about 1.5 to 3
  hours per terabyte. A rotating partial check is planned for large libraries.

## Meaning search at scale

Each passage stores 1,024 numbers (4 KB). Measured on random unit vectors, one search
comparing the question with every vector:

| Passages | Extra database | sqlite-vec, every vector (used) | Bits first, then exact (not used) |
| ---: | ---: | ---: | ---: |
| 30,000 | about 120 MB | 70 ms | 8 ms, finds 6 of the right 10 |
| 300,000 | about 1.2 GB | 0.7 s | 56 ms, finds 3 of the right 10 |

A 300-page book makes about 1,000 passages, so 300,000 passages is about 300 books, and
meaning search then adds about 0.7 s per search on this machine. That is acceptable now.
Faster methods that skip vectors lose real answers, so they wait until the benchmark
shows how much they lose on real text, where they do better than on random vectors.

**Embedding is the slow part, and it happens once.** Measured here at about 0.13 s per
passage of real book text on a 4-core CPU: a 300-page book takes about 2 minutes, and 100
books about 4 hours.
Indexing can stop and resume, and runs only for new text. Running the model on a GPU is
planned and should be many times faster.

The wider list of hard cases over a lifetime (conflicting sources, outdated advice, charts,
sensitive topics) is in [`edge-cases.md`](edge-cases.md).
