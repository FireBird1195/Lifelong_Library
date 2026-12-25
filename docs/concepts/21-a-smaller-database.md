# 21. A smaller database

## The idea

Your library is meant to last decades, and every backup copies the whole database. So a
database that is three times bigger than it needs to be costs you three times the disk,
three times the backup time, three times the off-site upload, forever. Before making it
smaller, measure where the space goes; guessing is how people optimise the wrong thing.

## Measure first

SQLite can report how many bytes each table and index uses (the `dbstat` table). For an
invented library of 100 books, with meaning search set up, it said:

```
meaning vectors   666 MB   <- 72% of the file
page text         123 MB   (60 MB of actual text)
passages           97 MB
everything else    45 MB
```

Three different problems, three different fixes.

## Fix 1: store each number in one byte

A meaning vector is 1,024 numbers, each stored in 4 bytes (a float32). Meaning search only
asks which vectors point in nearly the same direction as your question, not their exact
values. So each vector is scaled until its largest number is 127, and every number is
rounded to a whole number from -127 to 127: one byte each.

```python
numbers = [0.031, -0.112, 0.007, ...]  # 4 bytes each
peak = 0.112  # the largest, ignoring the sign
small = [35, -127, 8, ...]  # round(n * 127 / peak): 1 byte each
```

Rounding loses a little detail. Does it change answers? That is a measurement, not an
opinion: on 6,772 passages from real books and 304 real questions, 99.2% of every top 10
stayed the same, and the first result stayed the same for 99.3% of questions. The
benchmark scores did not move at all. Two cheaper-looking ideas, keeping only the first
half of each vector or one bit per number, changed a third or more of the answers, so
they were not used.

## Fix 2: do not store the same text twice

Search cuts each page into passages of a few lines. Each passage kept its own copy of
those lines, so all text was stored twice. Now a passage stores only where it starts
and ends in its page, and a **view** (a saved query that looks like a table) cuts the
text out when it is needed:

```sql
CREATE VIEW passage AS
SELECT s.id, ..., substr(<the page's bytes>, s.start_byte + 1, <length>) AS text
FROM passage_span s JOIN block b ON b.id = s.block_id;
```

Why bytes and not characters? SQLite's `substr()` on text stops at a NUL character, and
a page can contain one if the PDF did. Cutting the raw UTF-8 bytes always works.

## Fix 3: bigger database pages

SQLite stores everything in fixed-size pages, 4 KB by default. A 2,000-character page of
a book takes about 2.1 KB, so two never fit in one 4 KB page and nearly half of each is
empty. With 16 KB pages, seven fit and little is wasted. New libraries use 16 KB pages.

An existing library cannot change its page size in place, and the space freed by fixes 1
and 2 stays inside the file as empty pages. `lib compact` rewrites the file once:

```powershell
uv run lib check      # note: the database can be smaller (...): lib compact
uv run lib compact    # rewriting the database (50 MB) ... done: 50 MB -> 17 MB
```

It uses SQLite's `VACUUM`, which is a single transaction: if the power goes part way, the
old file is still whole.

## The result, and how to check it yourself

`scripts/scale_test.py` builds the same invented library every time (a fixed random
seed) and prints its size, by part, and how long searches take:

```powershell
uv run python scripts/scale_test.py --books 10,100
uv run python scripts/scale_test.py --books 10,100 --vectors
```

Before and after: 100 books with meaning vectors went from 931 MB to 325 MB; 1,000 books
without vectors from 2.6 GB to 1.3 GB. Search speed did not change beyond the normal
noise between runs. Numbers are in `docs/limits.md`.

## Check yourself

1. Why measure with `dbstat` before changing anything?
2. Rounding every number in a vector loses information. Why does it barely change which
   passages are found?
3. Why does the `passage` view cut text by byte position instead of character position?

<details><summary>Answers</summary>

1. Because the biggest part was not the one you would guess. The page text felt like the
   obvious target, but the vectors were 72% of the file. Fixing the text alone would
   have saved little.
2. Search compares directions, not exact values, and only the order of the closest
   passages matters. Rounding moves each vector very slightly, so only passages that
   were almost tied can swap places. The measurement on real books confirmed it: 99% of
   results stayed the same.
3. SQLite's `substr()` on text stops at a NUL character, which a page can contain. On the
   raw bytes it never stops early, so the text read back is always exactly what the
   page holds.

</details>
