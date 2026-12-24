# 08. Keyword search you can check

## The idea

Search has two jobs that pull in opposite directions:

* **Recall:** find the page even if you remember the words loosely, in another order, in
  lower case, without the accent.
* **Precision on spelling:** when you search for `ROW_NUMBER()`, `O(n log n)` or `C++`,
  the punctuation *is* the meaning.

So search runs in two layers.

## Layer 1: token search (SQLite FTS5 + BM25)

An **inverted index** is the index at the back of a book, built automatically: for every
word, the list of passages that contain it. SQLite's **FTS5** builds one. Its
`unicode61` tokenizer splits text into words on spaces and punctuation, and ignores case
and accents (`remove_diacritics 2`), so "Café" finds "cafe". It also handles Hindi.

**BM25** ranks the matches. A passage scores higher when your words are rare across the
library (they say more) and appear often in a short passage. Lower `bm25()` is better in
SQLite, which is why results are sorted ascending.

## The trap

FTS5 turns `ROW_NUMBER()` into two words, "row" and "number". So token search alone ranks
"Compare ROW NUMBER with the function spelling" as high as the sentence that actually says
`ROW_NUMBER()`. In the test fixtures it even ranks it *higher*. A system that trusted BM25
here would confidently show you the wrong page.

## Layer 2: the literal check

For each candidate, `search.py` looks for your exact text, ignoring case and allowing any
spaces or line breaks between words:

```python
re.compile(r"\s+".join(re.escape(p) for p in query.split()), re.IGNORECASE)
```

Exact hits are listed first and marked `[exact]`; the rest are marked
`[words only, not this exact spelling]`. `--exact` hides the rest.

If you type capitals, they count among exact hits: `EXPLAIN` lists the SQL page that says
`EXPLAIN` before a page that says "explain away". Typed in lower case, case is ignored.
(Added in Phase 3, after the larger benchmark caught it.)

## Never let your text become syntax

FTS5 has its own query language (`OR`, `NEAR`, `*`, `^`, `:`). If you search for
`ROW_NUMBER() OR "`, passing it straight in would either crash or silently mean something
else. `fts_query()` wraps every word in double quotes, so it is always a plain word. This
is the same idea as SQL parameters (`?`): data never becomes code.

## Passages, and why the index is disposable

Pages are cut into **passages** of whole lines, about 600 characters, overlapping by one
line so a phrase on a boundary still appears whole somewhere. Each passage keeps its exact
offsets into the page, so a hit can become an anchor: search prints a ready-made
`lib pin` command with a full line that is unique on the page.

The index lives in its own tables (`0003_search.sql`), and nothing permanent points into
them. `sync()` keeps it in step with the archive: only the current edition of each live
work is indexed, and deleted works drop out. `lib index --rebuild` throws it all away and
builds it again; a test checks that the answers come out the same.

## Your choices

* **Exact matches first, then words-only** (recommended, done), rather than hiding
  words-only matches. You often remember the idea but not the spelling.
* **Search the current edition only** (done). Old editions remain citable, not searchable.
  A `--all-editions` switch can come later if you miss it.

## Check yourself

1. Why does token search treat `ROW_NUMBER()` and "ROW NUMBER" as the same?
2. What could happen if your search text were passed to FTS5 without quoting?
3. Why is it safe to delete the whole search index?

<details><summary>Answers</summary>

1. The unicode61 tokenizer splits on punctuation, so both become the words "row" and
   "number". Only the literal check sees the underscore and brackets.
2. Words like OR, NEAR or a stray quote would be read as query syntax: an error, or a
   different query than you meant.
3. It is built entirely from the archive and nothing permanent refers to it. Rebuilding
   gives the same results; anchors point at page blocks, not passages.
</details>
