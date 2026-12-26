# 0020. The meaning floor, measured again: kept at 0.50

Confirms point 6 of `docs/concepts/15-meaning-search.md` (the 0.50 floor) after the move
to full precision (decision 0018).

## Context

A page that shares none of your words is shown only if its similarity to the question
reaches a floor. The floor was set to 0.50 before anything was measured, when meaning
search used the 8-bit model. In the cases checked, full-precision vectors gave lower
similarities than the 8-bit ones, and nobody had checked the floor again.

The first real `lib ask` runs on the public books suggested a problem: "How do I stop
overspending?" found nothing, though one page advises keeping a fixed share of every
payment: the closest page scored 0.41. On the public benchmark, a quarter of the right
pages for meaning-only questions score below 0.49:

| Right answers on public dev, by similarity | min | 5% | 10% | 25% | median |
| --- | ---: | ---: | ---: | ---: | ---: |
| full precision | 0.276 | 0.374 | 0.403 | 0.486 | 0.564 |

The floor is also what keeps "nothing" questions empty. Their best pages on dev score
0.708 (ROW_NUMBER in pandas), 0.596, 0.469, 0.436 and 0.418, so no floor separates them
from right answers. A lower floor finds more right pages and lets more wrong ones through.

## Options

Each floor run with everything else unchanged. MRR counts questions that have an answer;
"abstain" is the share of questions the books do not cover that got nothing back. p is
the paired randomization test against 0.50.

**Public books** (7 invented books, 47 pages):

| Floor | Dev MRR (147) | Dev abstain (22) | Holdout MRR (42) | Holdout abstain (6) |
| ---: | ---: | ---: | ---: | ---: |
| 0.50 | 0.805 | 0.91 | 0.821 | 1.0 |
| 0.45 | 0.869 (p = 0.002) | 0.86 | 0.845 (p = 1.0) | 1.0 |
| 0.40 | 0.915 (p < 0.001) | 0.73 | 0.929 (p = 0.06) | 0.83 |

**The owner's bought books** (7 books, 6,772 passages, 69 private questions written
before this measurement; the books and questions stay out of the repository):

| Floor | MRR (61) | Hit@10 | Abstain (8) |
| ---: | ---: | ---: | ---: |
| 0.50 | 0.551 | 0.803 | 0.88 |
| 0.45 | 0.553 (p = 1.0) | 0.820 | 0.63 |
| 0.40 | 0.553 (p = 1.0) | 0.820 | 0.25 |

On real books, lowering the floor finds one more page in 61 questions, and returns pages
for 2 (at 0.45) or 5 (at 0.40) more of the 8 questions the books do not cover: what the
lower floor lets through there is mostly near misses. Why the public books behave
differently was not measured; one guess is that their short, invented pages each say one
thing, so a paraphrase has fewer close rivals.

## Decision

**The floor stays at 0.50 for search.** The public dev gain is real, but it does not carry
over: the holdout does not confirm it at 0.45, and the real books show almost no gain and
a clear loss of honest "nothing" results.

For `lib ask` the trade is different: the model sees the quotes and can still reply
`NOT COVERED`. Whether a lower floor helps answers is measured with the answer benchmark
(`docs/concepts/24-measuring-answers.md`), not assumed. A first try, on the public dev
questions with Qwen3 4B (before the checker fixes and new rules of decision 0021): at
0.40 the right page reached the model more often (79% to 95% of covered questions), but
the score fell from 0.55 to 0.51 (p = 0.67) and answers took twice as long. A guess, not
measured: more quotes give a small model more chances to stray. Not kept; worth trying again with a stronger
model.

## Consequences

* "How do I stop overspending?" still finds nothing on the public books. That is a known
  limit, recorded in `docs/limits.md`.
* The floor must be measured again whenever the meaning model changes: similarities from
  different models are not on the same scale.
* Revisit when your own questions (`lib eval add`) say otherwise.
