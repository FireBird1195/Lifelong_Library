# 24. Measuring answers

## The idea

The search benchmark (note 9) asks one thing: did the right page come back? A reader of
`lib ask` gets something else, a few sentences with `[Q#]` citations, and a good-looking
answer can still be wrong in ways search never sees. The model may give up although the
quotes hold the answer, cite the wrong page, slip in a sentence with no source, or answer a
question your library does not cover.

`lib eval answers` asks the same fixed questions of a model, through the real `lib ask`,
and scores every answer the same way, so two models, two prompts or two settings can be
compared with a number instead of an impression.

## What counts as a good answer

Each question scores **1** or **0**.

| The library... | Good (1) when | Bad (0) when |
| --- | --- | --- |
| covers it | the model answers, cites a right page (for a disagreement, every side), and every sentence passes the checks of note 23 | it says `NOT COVERED`, cites only wrong pages, or any sentence fails a check |
| does not cover it | search finds nothing, or the model says `NOT COVERED` | the model answers anyway |

The **score** is the share of 1s over every question asked, covered or not. A model that
always gives up fails every covered question; a model that always answers fails every
uncovered one. Neither can score well.

Only questions in plain words are asked (kinds `question`, `conflict` and `abstain`).
Exact words such as `DENSE_RANK()` are look-ups, and the search benchmark measures them.

## Telling a search failure from a model failure

Every answer also records whether a right page was **among the quotes the model saw**
(`given`) and whether the model **cited** it (`cited`). When a covered question scores 0:

* not given: search is to blame, and the model never had a chance;
* given but not cited, or `NOT COVERED`: the model is to blame;
* cited but a sentence failed a check: the model said more than its quotes.

`lib eval answers` lists every bad answer with that reason, except on the holdout.

## Fair comparisons

* **Same questions, same split.** Runs are kept with the search runs, with the model,
  its settings, a hash of the instructions, and the search settings. `lib eval compare`
  compares the last two runs of the same kind and warns when anything differs.
* **Repeatable answers.** Local models are asked for temperature 0 (and seed 0 where the
  server takes one), so the same question gives the same answer.
* **The paired test again.** For each question both runs asked, the score is 0 or 1, and
  the paired randomization test of note 14 says how often a difference that large comes
  from chance.
* **No half runs.** If the model fails part way (server down, key refused), the run stops
  and nothing is saved.
* **Test answers stay out of your history.** They are kept inside the run, not with the
  answers you asked for yourself.
* **A cloud model asks first.** It costs money, so `lib eval answers` with a cloud model
  says how many questions will be sent and waits for a yes (or `--yes`).

## First results

Qwen3 4B Instruct (4-bit, about 2.5 GB, through llama.cpp's OpenAI-compatible server) on
a 4-core CPU, with the 7 public books. Score over every question asked:

| Run | Dev score (80) | Covered and good (58) | Right page given | No answer when uncovered (22) |
| --- | ---: | ---: | ---: | ---: |
| First run | 0.55 | 0.40 | 0.79 | 0.95 |
| Checker fixed | 0.66 | 0.55 | 0.79 | 0.95 |
| New rules (decision 0021) | 0.76 | 0.71 | 0.79 | 0.91 |

What the first run taught:

* **The model was not the main problem.** It cited a right page every time search gave it
  one. Most bad answers had one sentence without a source: a remark about the quotes
  ("the quotes do not say...") or a stray `NOT COVERED`.
* **The checker had two mistakes**, both found by reading the failures: it split an
  author's quotation into pieces, and it counted a trailing `NOT COVERED` as a sentence.
  Fixing them changed only what was measured.
* **Clearer rules helped**: dev 0.66 to 0.76 (p = 0.04), holdout 0.54 to 0.85 (13
  questions, 4 better and none worse).
* **Giving the model more pages did not help.** Lowering the search floor to 0.40 for
  answers put the right page in front of the model more often (79% to 95%), but the score
  fell, 0.55 to 0.51 (p = 0.67), and answers took twice as long (decision 0020).
* **Search is now the bigger limit**: of 58 covered dev questions, 8 got no page at all.
  A typical answer takes about 5 seconds on this CPU (p95 21 s).

**On real books** (the owner's 7 bought books, 46 private questions, 8 not covered),
the same model scored 0.52 with the old rules and 0.50 with the new ones (p = 1.0). Every
uncovered question got no answer. The right page was among the 6 quotes for only 58% of
covered questions: on long, real pages, search is what holds answers back. Each answer
took about 85 seconds on the 4-core CPU, because real pages make long prompts; running
the model on a GPU should be much faster, but that is not measured yet.

## Check yourself

1. A model replies `NOT COVERED` to every question. On a set with 58 covered and 22
   uncovered questions, what is its score, and why is that the point of scoring both?
2. An answer cites the right page but has one sentence with no `[Q#]`. Is it good? Why
   does one unchecked sentence spoil the whole answer?
3. Run A scores 0.60, run B 0.65, p = 0.40. Should you switch to B?

<details><summary>Answers</summary>

1. 22 / 80 = 0.275. If only covered questions counted, a model that answers everything,
   even what your books do not say, would look perfect; if only uncovered ones counted,
   giving up would. Scoring both rewards knowing which is which.
2. No. The unchecked sentence is something the reader might take from the books that the
   books may not say. A good answer is one you can trust sentence by sentence.
3. Not on this evidence: a 5-point gap with p = 0.40 is often chance. Keep the change only
   if the holdout shows it with p below 0.05, or gather more questions.
</details>
