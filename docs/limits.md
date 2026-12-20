# Limits and edge cases

What the library does with large collections and with bad files, as **tested**, not as
hoped. Each row says what happened in a probe run on 2026-12-20 (Linux, 4 CPU cores), and
what is planned where the behaviour is not good enough yet. When a fix lands, its row
changes and a test keeps it true.

## Bad and unusual files

| Case | What happens today | Verdict | Plan |
| --- | --- | --- | --- |
| Same file imported twice, or renamed | Second import says `reused`; still one work | good | |
| Scanned pages (images, no text) | Imported, marked `no_text` with the page numbers; not searchable | honest, incomplete | OCR in the "hard PDFs" step |
| File names with spaces, accents, Hindi, `.PDF` | Imported normally | good | |
| Missing file | Clear error, nothing stored | good | |
| Disk full while copying the file | Clean error; nothing recorded; temporary file removed | good | Check free space before copying |
| Disk full while writing the database | Clean error; database intact; retry after freeing space works | good | |
| Laptop crash or killed process mid-import (tested at 4 moments) | Database always intact; retry imports normally | good | |
| Three imports at the same time | All three succeed | good | |
| 1,500-page PDF (1.1 MB) | 3.8 s, 70 MB of memory | good | |
| Corrupt or truncated PDF, empty file, not really a PDF | Refused, but as a raw Python error, not a plain message | **gap** | One plain "could not read this file" message |
| Password-protected PDF | Refused with a clear message | good | |
| PDF that opens **without** a password but has copy/print restrictions (common) | Refused as if it needed a password | **gap** | Open it with the blank password, as PDF readers do |
| AES-encrypted PDF | Crashes with "cryptography is required" | **gap** | Add the `cryptography` dependency; plain message |
| Any import that fails after the copy step (the four gaps above, or a crash) | The copied file stays in `blobs/` with no record: invisible, wasted space | **gap** | `lib check` reports such files; a cleanup command removes them |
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
  2.4 GB of database each snapshot is 2.4 GB. A retention rule (keep 7 daily, 4 weekly,
  12 monthly) is planned.
* **Checking every file takes as long as reading the disk.** Hashing runs at about 1.2 GB/s
  on this machine, so an external drive (100 to 200 MB/s) is the limit: about 1.5 to 3
  hours per terabyte. A rotating partial check is planned for large libraries.
