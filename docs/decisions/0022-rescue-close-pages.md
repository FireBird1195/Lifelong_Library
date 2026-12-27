# 0022. A reranker rescues pages just under the meaning cut-off

Changes point 6 of `docs/concepts/15-meaning-search.md`. The 0.50 cut-off from decision
0020 stays; a second check now decides about the pages just under it.

## Context

The owner's first hands-on test of `lib ask` asked 12 everyday questions. "Should I work
long hours to get ahead?" found nothing in the public books, though two of them discuss
it. The benchmark had few questions worded the way people talk, so 64 were written
first, before any fix was tried:

* 38 on the public books, now in `tests/fixtures/eval-tasks.jsonl` (ids `life-…`): 30
  that the books cover, in plain words that avoid the books' own, and 8 that they don't,
  such as "how do I train my dog to sit?".
* 26 on the owner's bought books, plus 6 they don't cover, kept private. Their right
  pages were found by searching the book text for the topic, not from what search
  returned, so no method being tested chose its own answers.

Today's search found the right page in the first six results (what `lib ask` gives the
model) for 70% of the new public dev questions and all of the private ones. The 7 public
misses all had the same cause. The right page was the closest or nearly the closest by
meaning, at 0.43 to 0.49, just under the cut-off, and no page had all the question's topic
words. In a small library, everything is a little far away.

Decision 0020 showed why the cut-off can't simply move. Questions the books don't cover
also have pages at 0.44 to 0.71, and on the bought books a lower cut-off mostly let
those through.

## Options

A *reranker* (cross-encoder) reads the question and the page together and scores how
well the page answers it, which a distance between two vectors can't. All runs below use
the full-precision meaning model; "good" is the share of questions where the right page
is in the first six, or, for a question the books don't cover, nothing comes back. p is
the paired randomization test.

1. **gte-reranker-modernbert-base (149 M numbers) deciding every meaning-only page down
   to 0.30.** It found the right page for 99% of public dev questions, but its scores for
   pages unrelated to uncovered questions (median best 0.80) overlapped with right pages
   (median 0.86). Correct "nothing" results fell from 93% to 28%. Rejected.
2. **ms-marco-MiniLM-L6-v2 (23 M numbers) deciding every meaning-only page.** The opposite
   problem: it rates many right pages near 0 when they share few words with the question,
   so pages that pass today were dropped (public dev 0.80 to 0.75). Rejected.
3. **The same MiniLM, only for pages under the cut-off (chosen).** Pages at 0.50 or more
   count as before. The 20 closest pages between 0.30 and 0.50 are read by the reranker,
   and count only if it scores them at least 0.05. The value 0.05 was chosen on dev
   questions: 0.01 kept a page for "knee surgery recovery" on the bought books, and 0.1
   rescued fewer right pages.

The Qwen3 reranker tried in decision 0018 needs PyTorch and was not tried in this form.

## Results (option 3)

| Library | Split | Good before | Good after | Better / worse | p |
| --- | --- | ---: | ---: | ---: | ---: |
| Public books (255 questions) | dev (196) | 0.821 | 0.862 | 8 / 0 | 0.008 |
| | holdout (59) | 0.864 | 0.898 | 2 / 0 | 0.50 |
| Bought books (101 questions) | dev (84) | 0.750 | 0.750 | 0 / 0 | 1.0 |
| | holdout (17) | 0.941 | 0.941 | 0 / 0 | 1.0 |

Correct "nothing" results are unchanged in all four (27 of 29, 7 of 7, 10 of 11, 3 of 3).
Public dev MRR rose from 0.789 to 0.838. On the bought books nothing changes, because
their misses are a different problem: the right page is found but ranked 7th to 10th, or
it is not among the closest 50 passages at all.

**Answers.** The pages given to the model changed for 18 of the 131 public questions that
`lib ask` is measured on (Qwen3 4B Instruct, the same rules and checker). Five answers got
better and two got worse. "Should I work long hours to get ahead?" and "how do I deal with
missing data in a table?" now get cited answers instead of "not covered". Both worse
answers cited the right page but added a sentence about the other quotes with no source,
which the rules forbid. Five better and two worse is not enough to rule out luck (sign test
p = 0.45). The search result is the measured gain; the answers point the same way.

**Cost.** 91 MB more to download (`lib meaning setup` fetches it with the meaning model,
from a pinned revision with each file's SHA-256), and about 0.1 s per search on a 4-core
CPU. Without the reranker, search works exactly as before.

## Decision

Keep option 3: `meaning.RERANKER`, and `RESCUE_FLOOR = 0.30`, `RESCUE_MIN = 0.05` and
`RESCUE_CANDIDATES = 20` in `search.py`. A rescued page says so in `lib search` ("just
under the cut-off, kept by the reranker").

The pages that stay under the cut-off are no longer thrown away. `search(...,
include_weak=True)` returns them after the real results, marked `weak` and closest first,
so an app can show "the closest pages" when nothing counts. `lib search` uses that to say
why it found nothing. `lib ask` never uses them.

## Consequences

* MiniLM goes by shared words more than by meaning. It vouched for one wrong page: "should
  I keep going because I already invested so much?" now gets a page about not investing
  too early, and the right page, about sunk costs, is still missed. The model read the
  quote and answered from it, without citing a right page.
* Measure again when the meaning model, the cut-off or the reranker changes.
* The bought-book misses (right pages ranked just below sixth) need a different fix, such
  as re-ordering the top results. The Qwen3 reranker did that best in decision 0018, but
  not by enough to rule out luck.
