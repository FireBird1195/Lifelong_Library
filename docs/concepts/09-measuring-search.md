# 09. Measuring search

## The idea

"This feels better" is how search quietly gets worse. Every change to search (a new
chunker, a new ranking, meaning-based search in Phase 3) helps some questions and hurts
others, and you only notice the ones you happen to try. A **benchmark** is a fixed list of
questions whose right answers you already know. Run it before and after a change, and the
change has to win on numbers, not on a feeling.

## A question with a known answer

Each benchmark question has a **kind** and one or more acceptable answers:

| Kind | What it tests | Example from the public set |
| --- | --- | --- |
| `exact` | The spelling is the meaning | `ROW_NUMBER()`, `O(n log n)` |
| `words` | Keywords, the way you type into a search box | `left join NULL` |
| `question` | A natural question, using the book's words plus everyday ones | `what does a left join keep?` |
| `meaning` | The idea, in different words from the book's | `throwing good money after bad` |
| `conflict` | Two works that answer differently; **both** must be found | `earn money` |
| `abstain` | Something your library does **not** contain | `photosynthesis` |

For your own questions, the answer comes from a citation you pinned yourself:

```
lib eval add "how do I number rows within a group?" --anchor anc_... --kind question
```

A hit counts as right if it is from the same work **and its page contains the quoted
text**. Not "page 2 of edition A": if you import a new edition and the lesson moves to page
3, the question still works. A test checks exactly that.

## The numbers

* **Hit@k:** the share of questions with a right page somewhere in the first k results
  (k = 1, 5, 10). People often call this "recall@k", but recall means "how many of *all*
  the right pages did you find", which needs every right page to be known. We only know
  one right page per question, so we say Hit@k.
* **MRR**, mean reciprocal rank: score 1 if the first right page is result 1, 1/2 if it is
  result 2, 1/3 for result 3, ... and 0 if it is not in the first 10; then average. Hit@10
  says "is it there at all"; MRR says "is it near the top".
* **Abstention rate:** of the questions with no answer, the share where search returned
  nothing. A system that always shows *something* is guessing, and you would cite the
  guess. This number keeps a future "smarter" search honest.
* **Latency p50 / p95:** the median search time, and the time that 95% of searches beat.
  Averages hide the slow searches you actually notice; p95 shows them.

Worked example: four questions whose first right pages are at ranks 1, 2, 7 and "not
found". Hit@1 = 1/4, Hit@5 = 2/4, Hit@10 = 3/4, MRR = (1 + 1/2 + 1/7 + 0) / 4 = 0.41.

## What the first run showed

On the public corpus (three short invented books, 65 questions), today's keyword search
scores:

| Kind | Hit@1 |
| --- | --- |
| exact | 1.00 |
| words | 1.00 |
| question | 0.00 |
| meaning | 0.00 |
| conflict (both sides in the top 5) | 0.75 |
| abstain (returned nothing) | 1.00 |

The zero for natural questions is the useful finding. Keyword search requires **every**
word to appear, so "what does a left join keep?" fails because the page never says "does".
Typing a question, the way most people search, finds nothing at all. Now that this is a
number, a fix can be measured, and so can its cost: a looser search that answers questions
must not start "finding" photosynthesis in a SQL book.

That fix (filler words dropped, word forms matched; see note 08) was measured on keyword
search alone, then with meaning search:

| Set | Keywords only, MRR | p | Abstain | With meaning, MRR |
| --- | --- | --- | --- | --- |
| Public dev (169 questions) | 0.456 to 0.497 | 0.03 | 1.00 to 1.00 | 0.824 to 0.827 |
| Public holdout (48) | 0.524 to 0.524 | 1.0 | 1.00 to 1.00 | 0.780 to 0.780 |
| Private, 7 bought books (69) | 0.098 to 0.189 | 0.03 | 1.00 to 1.00 | 0.524 to 0.537 |

It helps when meaning search is not installed, and changes nothing when it is, because
meaning search already finds these pages. The looser rule (half the topic words) scored
higher on keywords alone (0.68 on public dev) but dropped abstain on the real books from
0.88 to 0.38, so it was not kept.

## When sources disagree

Two of the public books disagree on purpose. *Deciding Well* says money that lasts comes
from owning things that grow and that wealth does not come from longer hours. *Income
First* says sell a skill, work longer hours, and do not invest until income is steady.
Neither is "the answer": which one fits depends on your situation, and that judgement is
yours.

So the library has a rule, recorded in decision 0008: **show a disagreement, never average
it.** A blended answer ("balance investing and working") would sound wise and be cited to
nobody, because neither book says it. The later answer phase must instead say that the
sources disagree, give each position with its own citation, and leave the choice to you.

The answer phase will show the positions **side by side**, one column per source, each
with its quotes and citations, and with neither styled as the winner. You can see the
retrieval half today with `lib search "earn money" --side-by-side`.

An answer can only show a side it retrieved, so this starts in search. A `conflict`
question names one page per side, and counts as found only when **every** side is in the
results. Its rank counts from where the last side appeared, so with two sides, rank 1
means "results 1 and 2 are the two sides". Finding one side and missing the other is a
miss, because that is exactly the failure that makes one book look like the truth.

Today, the three keyword conflict questions find both sides; the one phrased as a natural
question ("how do I earn more money?") finds neither, for the same reason as other
questions.

To save a disagreement from your own books, pin one quote on each side:

```
lib eval add "should I pay off debt or invest?" --kind conflict --anchor anc_A --anchor anc_B
```

## Overfitting, and the holdout

If you look at the same questions while tuning, you end up fixing *those questions*
instead of search. About one question in five is set aside as a **holdout**, chosen by a
hash of its text so nobody picks which. The rules:

1. Tune while looking at `lib eval run` (the dev part, which lists what it missed).
2. Before keeping a change, run `lib eval run --split holdout`. It prints numbers only.
3. If dev improved and holdout did not, the change fitted the questions, not the problem.

## Every run is kept

Each run is saved in the library with its settings (chunker, passage size, candidates,
how many works and passages) and a fingerprint of exactly which questions were asked.
`lib eval compare` shows every metric before and after, lists the questions a change
fixed, broke or moved, and warns if the two runs asked different questions or used
different settings. Questions are never edited: you retire one and add a corrected one, so
old runs stay comparable.

## Your choices

* **Write your own questions as you study** (recommended). The public set proves the code
  works; only questions from your own books tell you whether search works *for you*. A
  good target is 100, spread across the kinds, with about 10 abstain questions and,
  whenever two of your books disagree, a conflict question for it.
* **Ask questions the way you really would.** If you would type a question, save a
  question, even though keyword search fails it today. The benchmark should measure your
  habits, not flatter the engine.

## Check yourself

1. Search returns the right page at rank 3 for one question and misses another entirely.
   What are Hit@1, Hit@5 and MRR over these two questions?
2. Why does a right answer check "the page contains the quote" instead of "file page 42"?
3. A change raises dev Hit@5 from 0.70 to 0.85 and leaves holdout at 0.70. What do you do?

<details><summary>Answers</summary>

1. Hit@1 = 0, Hit@5 = 1/2, MRR = (1/3 + 0) / 2 = 0.17.
2. Page numbers change between editions; the text does not. Checking the text keeps a
   question valid when you import a new edition, while still requiring the right work.
3. Do not keep it as is. The gain probably came from fitting the dev questions. Look for
   the general idea behind it, or add more questions, and check the holdout again.
</details>
