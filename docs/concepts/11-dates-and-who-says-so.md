# 11. Dates, and who says so

## The idea

Advice ages. A money book from 1997 and one from 2020 can both be right for their time,
and a health passage from 2003 may have been replaced since. If a search result hides when
its source was written, you weigh a 29-year-old opinion the same as last year's. So every
result now carries its year, and older sources say their age:

```
Deciding Well (1997, 29 years ago), page 4
Income First (2020?), page 2
```

The question mark means the year is the app's guess and you have not confirmed it yet.

`recorded_at` cannot do this job: it says when *you* added the book, not when it was
written. Publication years are separate facts (edge cases T1 and T2 in
`docs/edge-cases.md`).

## A fact has a source

The same question from note 04, "who says so?", applies to a book's details. Each
catalogue fact in the `work_fact` table carries one of three sources:

| Source | Example | Shown as |
| --- | --- | --- |
| `owner` | You ran `lib set wrk_... --published 1997` | the value |
| `file` | The PDF's own title field | the value |
| `guess` | A year found on the copyright page, or the file name used as a title | the value with `?` |

When facts disagree, yours wins, then the file's, then a guess; within one source the
newest wins. A guess can never overrule you, however recent it is.

Facts are append-only, enforced by two triggers like the journal's (note 05). A correction
is a newer fact, so `lib facts wrk_...` can show the title the file gave, the one you set,
and when. The `work.title` column keeps the current winner only so that reads stay fast.

## Work years and edition years

A book has two dates worth knowing: when it was **first published** (how old the ideas
are) and when **this edition** was published (how old this text is). The first belongs to
the work, the second to one edition, and the database refuses an edition year without an
edition. Results show the first year when known, because that is the age of the advice.

## Guessing, carefully

A copyright page usually says `Copyright © 1997, 2011` or `First published in 2020`. The
guesser reads only the 12 pages at each end of the book, and a year counts only when it
follows its mark directly. That narrow rule matters: real copyright pages also mention
"the Copyright Act of 1976" or "the Copyright, Designs and Patents Act 1988", and a looser
rule took those laws' years for the book's. Years in the body text ("in 1929 the market
crashed") are never read, and years after this one are not believed.

From the marks it finds:

* `First published ...` gives the first year.
* Two or more copyright years give first = the earliest, this edition = the latest.
* One copyright year gives this edition's year only, because a new edition prints its own
  year and the first one may be older.

It is still a guess, so it shows `?` until you confirm or correct it. `lib facts` prints
the exact `lib set` command that confirms every guess at once.

## Check yourself

1. A file's title field says "Untitled", you set the title to "Deep Work", and a later
   import of a new edition carries the file title "Deep Work (2nd ed.)". Which title shows?
2. A copyright page reads "Copyright © 2011. Protected under the Copyright Act of 1976."
   What does the guesser record, and why not 1976?
3. Why are dates stored as facts with a source instead of two plain columns on `work`?

<details><summary>Answers</summary>

1. "Deep Work". Your fact outranks any file fact, whenever the file fact arrives. (In fact
   a new edition does not record a title at all once the work has one.)
2. Only this edition's year, 2011, with a question mark. 1976 follows "Act of", not the
   copyright mark, so it is the law's year. With one copyright year the first publication
   may be older, so the first year stays unknown.
3. A plain column cannot say who set it. A guess and your confirmed year would look the
   same, a later guess could overwrite your correction, and the old value would be lost.
</details>
