# 07. Plan versus evidence

## The idea

Your 72-month plan says *what you intend to study*: month 1, assignment M01-A, concept
M01-C03 "Window functions and ranking", tier **master**. That is valuable, and it is not
evidence. The plan cannot tell you that a book explains window functions well, or on
which page. Only the archive can, through an anchor you checked yourself.

Systems that blur the two end up "citing" the plan as if it were a source. So this code
keeps them apart and lets them meet in exactly one place.

## Three separate things

1. **The plan snapshot** (`plan_snapshot`, `plan_month`, `plan_resource`, `plan_concept`):
   a read-only copy of one version of your plan, identified by the hash of the plan
   document (`manifest.sha256`). Importing the same version twice does nothing. A revised
   plan becomes a *new* snapshot beside the old one, exactly like a new edition of a book.
2. **The bridge** (`plan_link`): "I will study M01-A from this work", optionally narrowed
   to one anchor. You make every link; nothing is guessed from URLs or titles.
3. **What happened** (`study_event`): you read, practised or recalled a concept, with a
   result (`easy`, `ok`, `hard`, `failed`) and two clocks like the journal. Append-only.

## State is computed, never stored

The plan file says every assignment is `planned`. We do not copy that into a column and
update it, because a stored status drifts from reality (you delete the book, the status
still says "linked"). Instead `plan.month()` computes it every time:

* **planned**: nothing linked, nothing logged
* **linked**: you chose a live work to study it from
* **started**: you logged at least one study event for one of its concepts

Delete the linked work and the assignment goes back to "planned" on its own.

## Validation happens before writing

`plan.validate()` checks the whole file first: the manifest's promised counts match,
every ID is unique, every concept names a real assignment, every assignment a real month,
every tier is known. A bad file is refused whole; there is never a half-imported plan.

## Searching safely

`lib plan find "100%"` must find a concept containing "100%", not every concept. In SQL
`LIKE`, `%` and `_` are wildcards, so the code escapes them. This is the same class of bug
as the `ROW_NUMBER()` trap that Phase 2 search will face: punctuation that a query engine
treats as syntax.

## Commands

```powershell
uv run lib plan import "C:\path\to\plan.json"
uv run lib plan month 1
uv run lib plan find "window"
uv run lib plan link M01-A wrk_...                 # optionally --anchor anc_...
uv run lib plan log M01-C03 practice --result hard --note "ties confused me"
uv run lib plan progress
```

Your plan file is private and is never committed. The tests use an invented
`tests/fixtures/plan-sample.json` in the same shape.

## Your choices

* **Concept IDs are tied to their snapshot** (done). If a new plan renumbers concepts,
  your old study events still point at the version you studied under.
* **Results are four words, not a 1-10 score** (recommended, done). Spaced repetition in
  Phase 5 needs "how hard was recall", and four honest buckets are easier to log in
  three seconds than a number.

## Check yourself

1. Why is the plan not allowed to count as a source for an answer?
2. You delete the book linked to M01-A. What state does M01-A show, and why?
3. Why does `lib plan find "%"` need special handling?

<details><summary>Answers</summary>

1. It records intention, not content. Only an anchor shows that a specific passage says
   something; citing the plan would make answers look sourced when they are not.
2. "planned" again (unless you logged study events). State is computed from live links
   and events each time, and a deleted work no longer counts.
3. In SQL `LIKE`, `%` matches anything, so an unescaped search for "%" returns every
   concept. Escaping makes it match the literal character.
</details>
