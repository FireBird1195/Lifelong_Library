# 04. Durable citations

## The idea

A citation is a promise: "this exact sentence is on this page of this edition." Most RAG
systems cite *chunks*, which are rebuilt whenever the index is rebuilt, so their citations
rot. Ours cite **anchors**, which are permanent and verified every time they open.

An anchor stores:

* the **block** it lives in (one page of one rendition, immutable),
* `start_cp` and `end_cp`: where the quote starts and ends, counted in Unicode **code
  points** (characters, not bytes; Python and SQLite both count this way, so Hindi or
  emoji do not shift offsets),
* the **quote** itself, plus 32 characters of **prefix** and **suffix** for context.

## Pinning (`anchors.pin`)

The quote must appear on the page **exactly once**. Zero times means you copied it wrong;
twice means the app cannot know which one you meant ("include more words"). The database
double-checks with a trigger: an anchor whose stored quote is not exactly the text at its
offsets is refused.

## Opening (`anchors.resolve`)

Every open re-checks from scratch:

1. Does the anchor exist? If not: **unavailable**.
2. Has its work or edition been deleted? If so: **unavailable**, and no text is returned,
   so deleted material never leaks.
3. Is the quote still exactly at those offsets? If not: **mismatch**.
4. Otherwise **ok**, plus whether this is the edition search currently uses.

It never "helpfully" finds a similar sentence elsewhere. A wrong citation that looks
right is worse than an honest failure.

## Typing a quote: invisible differences do not count

Testing with real books showed a problem: one book's PDF puts a **tab** between every
word, so a quote typed with ordinary spaces was "not on the page", although it looked
identical on screen. Books also use curly apostrophes (`won’t`) where keyboards type
straight ones (`won't`).

So `pin` matches what you *type* loosely and stores what the page *says* exactly:

* any run of spaces, tabs or line breaks matches wherever you typed a space;
* straight and curly quotes and apostrophes match each other;
* an accented letter matches whether it is stored as one character (`é`) or as a letter
  plus a combining accent (`e` + `\u0301`). Random-input tests (note 14) found this one:
  a quote typed on a keyboard failed to pin on a page that stored accents the other way;
* every letter, digit, capital and other punctuation mark must still match.

The anchor stores the page's own characters (tabs, curly quotes and all), so the database
check that the quote sits at its offsets stays exact. Search prints its suggested quote
with plain spaces, ready to copy.

## Pages: file page versus printed page

"File page 2" is the second page in the PDF file. The number printed on the paper may be
"xii" or "1". We store the printed label only when the PDF defines one, because pypdf
otherwise invents "1, 2, 3", and a guessed label is worse than none.

## Your choices

* **Page blocks first** (recommended, done; see `docs/decisions/0003-page-blocks-first.md`).
  Paragraph blocks come later as a new rendition.
* **Fail closed** (done): unavailable or mismatch, never a guess.

## Check yourself

1. Why count offsets in code points rather than bytes?
2. Edition B moves the lesson to page 3. What does your old anchor on edition A say?
3. Why is "the quote appears twice" an error instead of picking the first one?

<details><summary>Answers</summary>

1. In UTF-8 one Hindi letter takes 3 bytes and an emoji 4. Byte offsets would land in the
   middle of characters and differ between tools; code points are what both Python and
   SQLite's `substr` count.
2. Still edition A, file page 2, status ok, with "this is an older edition". It does not
   move to B, because B is different evidence.
3. Two identical sentences can carry different meanings in different paragraphs. Picking
   silently could cite the wrong one forever; asking for more words costs a few seconds.
</details>
