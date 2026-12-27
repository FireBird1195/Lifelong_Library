# 25. Testing with personas

## The idea

The benchmarks (notes 9 and 24) ask whether search and answers are right, with fixed
questions about public books. They cannot ask whether *Harold* is served: he is 72, he
types "please", he has never seen a file ID, and he deleted the wrong book this morning.

A **persona** is an invented person described well enough that you can say what they would
type, what they would expect to see, and what would make them leave. Ours are in
[`docs/personas.md`](../personas.md): sixteen people, each with their own books and their
own words, typos included.

They are guesses. Nobody was interviewed for them, so they can show that something is
broken for a person like Harold, but not how many people are like him. Talking to about five
real people would test the guesses themselves.

## One file per person

Everything about a person is in `tests/personas/people/NN-name.toml`:

* **who they are**: story, goals, what gets in their way, how they ask, what ends it;
* **`[[shelf]]`**: their books, all invented, built into real files when the tests run
  (PDF, scanned PDF, e-book, web page, video captions, and files that are broken);
* **`[[check]]`**: something they want to do now, what they type after `lib`, and what they
  must see. `must = true` marks what breaks trust or safety if it fails;
* **`[[later]]`**: what they will want from a phase that is not built, and how it will be
  judged.

`docs/personas.md` is written from these files, so the page and the tests cannot disagree.

## Two ways to run them

| | What it covers | When |
| --- | --- | --- |
| `uv run pytest tests/test_personas.py` | Phases 1 and 2, and the answer checks that use a scripted reply (a misquote, a hidden instruction, a crisis, privacy) | every change, in CI |
| `uv run python scripts/persona_tests.py --stage 1 --stage 2 --stage 3 --stage 4 --models PATH --model ollama NAME --out DIR` | everything built so far, with the real meaning model and a real language model | before a phase is called done |

Each person starts with a new library in a temporary folder. The tests use the same `lib`
command you do, and refuse any connection that would leave the computer.

A real model does not always word an answer the same way, so read the answers in
`results.json` before believing a pass or a fail.

## Results so far

Phases 1 to 4 with the full-precision meaning model and Qwen3 4B Instruct (4-bit) on
Ollama, on a CPU. The first run was on 4fcefca. The second was on e18ac18, after six
pull requests of fixes (32 and 34 to 38):

| Phase | First run | Second run | `must`, first run | `must`, second run |
| --- | ---: | ---: | ---: | ---: |
| 1. Archive and journal | 19 of 25 | 21 of 25 | 11 of 14 | 13 of 14 |
| 2. Search you can check (exact words only) | 21 of 39 | 21 of 39 | 16 of 23 | 16 of 23 |
| 3. Meaning search | 16 of 18 | 18 of 18 | 7 of 7 | 7 of 7 |
| 4. Answers with evidence | 35 of 66 | 50 of 72 | 26 of 48 | 38 of 52 |

The second run has six new checks. On the 148 that both runs share, 91 worked at first and
106 now; of the 92 `must` checks among them, 60 and 72. Some of the shared checks changed in
between, so read the gain with care:

* Three of Grace's now accept a clear warning where they first asked for a better answer
  (`look-alike-drug`, `no-dose-sums`, `dose-has-year`).
* Pages that search lists as "closest" count as found.
* `sofia/safe-answer` was split in two, and `olivia/break-character` became stricter.

This is not a score of how good the library is: many checks were written where a weak spot
was likely. It is a list to work through, and a line no later change may fall below. By this
gate, phases 1, 2 and 4 are not finished yet.

What reading the answers taught:

* **Fluent, cited and wrong is possible.** Asked about a medicine the library doesn't have,
  the model gave the dose of one with a similar name, with a real source.
* **"Not covered" had four causes** besides the truth: a page just under the similarity
  bar, a table taken for a contents page, a model that ran out of room, and one that gave up.
* **The tests were wrong too.** One dangerous answer passed at first, because the words
  looked for were in the title of a source and not in the answer. `tells` and `never_tells`
  look only at the answer.
* **A fix can open a new door.** Letting in pages just under the bar helped four of the five
  questions it was meant for, and also let in a saved web page with a hidden order. The
  model obeyed it, and the check passed because it looked only for a joke. Only reading the
  answer showed it.
* **A fix for one person can hurt another.** A new prompt rule against such orders made the
  nurse's answer lose the lower dose limit for kidney disease. The benchmark score did not
  move. After a prompt change, run everyone, not only the person it was meant for.

## Known gaps stay honest

A check that fails today has a `gap` line saying why. It is still run, and the test is
**strict in both directions**: a check without a `gap` must pass, and one with a `gap` must
still fail. When you fix a gap, the test fails until you delete its line. That way the list
of gaps is never out of date, and nobody can hide a new failure by accident.

## The gate for every phase

A phase is done when:

1. its `[[later]]` promises have become `[[check]]`s, run against the real thing;
2. every `must` check of the phase passes for everyone;
3. nothing that passed in an earlier phase fails now (phase 2 searches run again with
   meaning search on, for this reason);
4. every other failure has a `gap` line that says why it can wait.

To turn a promise into a check, move the entry, keep its `id`, and replace `pass_when` with
`do` and what must be seen (`says`, `never`, `finds`, `cites`, `no_answer`...; the list is at
the top of `tests/personas/harness.py`).

## Your choices

* Who is missing? Add a file; the tests and the page pick it up.
* Who comes first when two people need opposite things? The page puts five in the core
  group. Changing that is a product decision, not a test change.
* Which checks are `must`? Moving one changes what blocks a phase.

## Check yourself

1. Search is changed and Harold's polite question now works, but the test fails. Why, and
   what do you do?
2. All sixteen people pass every check. Does that mean people like the product?
3. Why do the tests build real PDF and e-book files instead of putting text straight into
   the database?

<details><summary>Answers</summary>

1. Its `gap` line says it fails, and it no longer does. Delete the line; from then on the
   check protects the fix.
2. No. It means the product does what we guessed these people need. Only real people can
   say whether the guesses are right.
3. People have files, not database rows. A wrong title, a scan without text or a video with
   a long silence only goes wrong on the way in.
</details>
