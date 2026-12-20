# 14. Tests that hunt for bugs, and numbers you can trust

## The idea

Two habits from the review of outside tools, both about not fooling yourself:

1. **Example tests only check what you thought of.** Random-input tests (Hypothesis)
   generate thousands of inputs you did not think of and check a rule that must hold for
   all of them.
2. **A better score can be luck.** With a hundred benchmark questions, MRR moves a few
   points by chance. A significance test says how likely the change is to be luck.

## Rules instead of examples

`tests/test_properties.py` builds pages from words with tabs, line breaks, non-breaking
spaces, curly quotes, accents in both storage forms, Hindi, emoji and code such as
`ROW_NUMBER()`, then checks:

| Rule | Why it matters |
| --- | --- |
| Any run of words copied from a page pins, or is refused only because it appears twice | A citation you can see must be citable |
| A pinned citation reopens to exactly the page's characters | Citations are evidence |
| A quote not on the page is always refused | No citation to text that is not there |
| Words typed from a page are always an exact hit on it | Search must find what you can read |
| Chunks cover every line, at the right offsets | A passage that falls between chunks is unfindable |
| The page checks never crash on any text | One odd page must not stop an import |

Each runs 60 random cases in CI (set `HYPOTHESIS_EXAMPLES=1000` to hunt harder). When a
rule fails, Hypothesis shrinks the input to the smallest page that still fails.

**What it found:** `café` typed on a keyboard is one character for the `é`; many PDFs store
`e` followed by a combining accent. They look identical, but pinning failed. The test
shrank the failure to the page `a a a a a café`. Quotes now match either form (note 04).

## Is the change real?

`lib eval compare` now ends with a line like:

```
MRR on the 52 questions both runs asked: 0.614 -> 0.702, p = 0.012 (unlikely to be chance)
```

It is a *paired randomization test*. If a change did nothing, each question's before and
after scores are interchangeable. So it swaps them every possible way (or 20,000 random
ways with a fixed seed, when many questions changed) and counts how often the total
difference is at least as large as the real one. That share is p. A change is kept when
the **holdout** improves with p below 0.05.

The maths is checked against ranx, an independent library used in research: Hit@k and
MRR agree on random inputs, and the p-values agree within 0.02 (`tests/test_eval.py`).
ranx is a test-only dependency; the app keeps its own 30 lines.

## Looking inside the database

Datasette (a development tool) opens the library read-only in a browser, so you can look
at works, pages, citations and runs without the app, which also proves the data does not
need the app to be read:

```powershell
uv run datasette serve "$HOME\LibraryData\archive.sqlite"
```

## Check yourself

1. A rule-based test passes 1,000 random pages. Does that prove the rule always holds?
2. A change raises dev MRR from 0.61 to 0.64 with p = 0.4. Keep it?
3. Why does the randomization test pair each question with itself instead of comparing
   the two averages directly?

<details><summary>Answers</summary>

1. No. It makes a failure much less likely for the kinds of input the generator makes,
   which is why the generator includes the odd cases real books have (tabs, accents in two
   forms, curly quotes). Inputs it never makes are still untested.
2. Not on that evidence. p = 0.4 means a change that did nothing would look this good
   about 40% of the time. Run the holdout; keep it only if the holdout improves with
   p below 0.05.
3. Questions differ a lot in difficulty. Pairing removes that variation, so the test sees
   only what the change did to each question, which makes it far more sensitive.
</details>
