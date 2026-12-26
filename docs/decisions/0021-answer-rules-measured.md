# 0021. Answer rules, measured

Changes the rules `lib ask` gives the model (`answers.SYSTEM`) and two details of the
checks in `docs/concepts/23-answers-you-can-check.md`.

## Context

The first answer benchmark run (`docs/concepts/24-measuring-answers.md`), Qwen3 4B
Instruct (4-bit, through llama.cpp's OpenAI-compatible server) on the 80 public dev
questions in plain words, scored 0.55. The model cited a right page every time search gave
it one, yet only 40% of covered questions got a good answer: 42 sentences failed the
"names a source" check. Reading every failure showed three causes.

1. **The checker split quotations.** An answer that quoted the author's words whole,
   several sentences long, with `[Q1]` after the closing quotation mark, was cut into
   sentences, and all but the last "named no source".
2. **A stray `NOT COVERED`.** The model sometimes answered, then added `NOT COVERED` at
   the end. The checker counted it as a sentence with no source.
3. **Remarks about the quotes.** "The quotes do not say how long...", "Therefore, based
   only on the quotes...", and for disagreements "Thus, the sources differ." None cite a
   quote, so none can be checked.

## Options and measurements

All runs: the same 7 public books, keyword + meaning search (floor 0.50), 6 quotes,
temperature 0. Score = share of good answers over every question asked; p = paired
randomization test.

| Change | Dev score (80) | Holdout score (13) |
| --- | ---: | ---: |
| First run | 0.550 | not run |
| Checker fixes 1 and 2 | 0.663 | 0.538 |
| ...and new rules | 0.763 (p = 0.04; 10 better, 2 worse) | 0.846 (p = 0.13; 4 better, none worse) |

On the owner's bought books (7 books, 46 private questions in plain words, 8 of them not
covered; checked again with the final checker), the new rules made no difference: 0.52 to
0.50 (p = 1.0; 1 better, 2 worse), with slightly more sentences passing their checks (0.90
to 0.92). There the limit is search, not the rules: the right page was among the 6
quotes for only 58% of covered questions, and every uncovered question got no answer.

A third checker fix came from the real books: a comma or full stop closing a quotation,
and single quotation marks inside one where the book has double ones, no longer count as
changed words. It changes no public score.

The checker fixes change what is measured, not what the model writes: they stop flagging
sentences that were fine. They are kept because they are right, not because the score
rose.

## Decision

* **The checker** ends a sentence at `.`, `!` or `?` or after a citation, never inside
  quotation marks; drops a `NOT COVERED` that follows an answer; and ignores closing
  punctuation and the style of quotation marks when it compares quoted words.
* **The rules** are kept: a clear gain on dev (p = 0.04), the same direction on the
  holdout with nothing lost, and no harm on real books. They now say: a sentence without a quote number is not allowed; do not
  describe the quotes or say what they leave out, and if they answer only part of the
  question, answer that part and stop; give each side of a disagreement its own sentence
  and numbers, then say they disagree in a sentence that cites both; reply with only
  `NOT COVERED` when the quotes do not answer at all.

## Consequences

* Answers are shorter and say less about what the books leave out. A reader who wants to
  know what is missing sees it from the sources listed, not from the model.
* The rules were tuned on dev questions written by the same author as the books. On the
  owner's books they neither helped nor hurt, so the gain may not carry over to real
  reading; the next gains there come from search.
* Each rule change is measured again with `lib eval answers`; the hash of the rules is
  saved with every run, so runs with different rules are flagged when compared.
* Still failing on dev: 8 covered questions where search found nothing, and answers
  that put one citation after a paragraph of several sentences.
