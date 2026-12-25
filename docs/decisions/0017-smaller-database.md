# 0017. A smaller database

## Context

A synthetic library of 100 books (60 MB of page text) made a 931 MB database once every
passage had a meaning vector. Measured with SQLite's `dbstat` table:

| Part | Size | Why |
| --- | ---: | --- |
| Meaning vectors | 666 MB | 1,024 numbers of 4 bytes per passage, and each 4 KB row spilled onto a second database page |
| Page text | 123 MB | a 2,000-character page fills most of a 4 KB database page; the rest is wasted |
| Passages | 97 MB | each passage kept a second copy of its text |
| Keyword index and the rest | 45 MB | |

Every backup snapshot copies the whole database (decision 0004), so this size is paid
again for each snapshot kept.

## Options

For the vectors, measured on 6,772 real passages from the bought books and 304 questions
(the public and private benchmark questions), comparing each top 10 with today's:

| Storage | Bytes per passage | Same top 10 | Same first result |
| --- | ---: | ---: | ---: |
| 4-byte numbers (before) | 4,096 | 100% | 100% |
| 2-byte numbers | 2,048 | 100% | 100% |
| 1-byte numbers, each vector scaled to its largest number | 1,024 | 99.2% | 99.3% |
| First 512 numbers only | 2,048 | 67% | 63% |
| 1 bit per number | 128 | 48% | 37% |

Shortening the vector (the model is trained so that its first numbers matter most) and
1 bit per number lose too many real answers. 1-byte numbers keep almost everything at a
quarter of the size. sqlite-vec compares 1-byte vectors directly (`vec_int8`), about as
fast as 4-byte ones.

For the rest: 16 KB database pages instead of 4 KB, so pages of text pack together; and
passages that store where they start and end in the page instead of a copy of the text.

## Decision

* **Vectors in 1-byte numbers** (`meaning.to_int8`). Cosine similarity ignores length, so
  each vector is scaled so its largest number is 127 and no scale is stored. The table
  has a row ID per vector, so a 1 KB row fits on a 4 KB page too. Vectors saved before
  are converted on first use, in seconds, instead of embedded again (hours).
* **Passages point into their page.** `passage_span` keeps character and byte positions;
  the `passage` view cuts the text out of the block. Byte positions, because SQLite's
  `substr()` on text stops at a NUL character and blocks keep the text exactly as read.
  The full-text index reads from the view when it needs the text.
* **16 KB pages** for new libraries. An existing library keeps its 4 KB pages, and the
  space freed by the two changes above stays inside the file, until `lib compact`
  rewrites it (`VACUUM`, one transaction, needs about twice the database's size free).
  `lib check` says when that would help.
* **A repeatable scale test**: `scripts/scale_test.py` builds the same invented library
  every time and prints size by part and search times, so the next change is measured
  the same way.

## Consequences

* 100 books with meaning vectors: 931 MB before, 325 MB after. 1,000 books without:
  2.6 GB before, 1.3 GB after (database 2.2 times the text, from 4.4).
* Benchmarks: identical scores before and after, public and private, with and without
  meaning search.
* Search speed is the same within the run-to-run noise; the slowest searches (a word on
  every page) are slightly faster, because less has to be read from disk.
* An existing library's file does not shrink until `lib compact` is run once.

## Revisit if

A new embedding model is used (check 1-byte numbers again on it), or vectors outgrow
memory and an approximate index (which skips vectors) is needed; or the database page
size starts to hurt small writes (it has not: writes here are whole books at a time).
