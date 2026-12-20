# 12. Results you can trust

## The idea

A search result is a claim: "this page says this". Four things can make that claim
misleading even when the words match, and each now has a visible answer.

| Risk | Edge case | What a result now does |
| --- | --- | --- |
| The same page fills the list | C4 | Each page is listed once, with "3 times on this page" |
| The caveat is on the next page | F1 | "continues on file page 43: ..." with how that page begins |
| The text is a bad scan | F2 | "text looks garbled: check the page before quoting" |
| A model's words look like yours | N4 | "written ... by a model, not by you" in the journal |

## One page, one voice

Search cuts each page into overlapping passages of about 600 characters (note 08), so a
phrase repeated on one page used to come back once per passage. Now the page's best
passage speaks for it, and the count of exact matches on the page is shown. The rule above
that, one *work* one voice, already holds: search only reads the edition each work
currently uses, so two editions of one book never appear as two sources. The first line of
every search says how many pages and how many works answered, so three pages from one
book are not mistaken for three books agreeing.

## The next page

Pages are one block each, so a result can end mid-argument: "Always pay off the smallest
debt first." on page 42, and "Unless a larger debt charges far more interest" at the top of
page 43. When a match falls within 400 characters of the end of its page, the result shows
how the next page begins, and `lib page ed_... 43` prints that whole page. The side-by-side
view adds the same line under each column.

The rule is deliberately simple: it sometimes points at a page that starts a new chapter.
A false "continues" costs one glance; a missed caveat can cost a decision.

## Garbled text

A scanned book has either no text (already reported at import, note 10) or a text layer
made by OCR, which can be wrong: "rn0ney" for "money", or worse, a wrong digit. Keyword
search still finds words on such pages, so the danger is quoting them as exact.

`quality.py` flags a page when its text looks wrong, for one of three narrow reasons:
characters that only appear when extraction failed; more than 6% of words that mix letters
and digits ("y0u", "k33p") or have no vowel ("tbnk"); or mostly single letters ("T h i s").
Clean books measured at most 1.5% such words, and a page with about one word in ten
damaged is caught. Code, tables of numbers, acronyms, units ("10km", "1990s") and other
scripts such as Hindi are not judged.

A flag is a warning, never a filter. The page stays searchable and citable. The import
receipt lists the pages, search results and `lib page` say so, and `lib pin` and `lib open`
print a note on stderr (so a script reading the printed ID still works).

## Who wrote it

Journal revisions record their author, `owner` or `model` (note 05). The label is now
shown: a model's draft reads "written ... by a model, not by you", and your own rewording
of it, a newer revision, does not.

## Check yourself

1. A page says "pay yourself first" four times. How many results does it give, and why
   not four?
2. Why does the garbled-text check never hide a page?
3. Why does `lib pin` print its garbled-text note to stderr instead of stdout?

<details><summary>Answers</summary>

1. One, marked "4 times on this page". Four results would push other pages, and other
   books, out of the list, and look like four separate pieces of evidence.
2. It is a guess about quality, and the page may be the only source you have on a topic.
   Hiding it would turn a warning into a silent loss; showing it with a note lets you check
   the printed book.
3. Scripts, like the README's examples, read the anchor ID from stdout. The note still
   reaches you on the screen without changing what the script reads.
</details>
