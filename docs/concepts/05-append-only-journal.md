# 05. The append-only journal

## The idea

Your journal holds **thoughts**, **beliefs**, **decisions**, and **reviews** of decisions.
Its job is to be honest about your past, so it never overwrites anything.

* An **entry** is the identity ("my decision to learn SQL first").
* A **revision** is one immutable version of its words. Editing adds revision 2; revision 1
  stays. Database triggers refuse any `UPDATE` or `DELETE` on revisions.

## Two clocks (bitemporal time)

Every revision has:

* `occurred_at`: when it happened, which you may set ("I decided this on Monday").
* `recorded_at`: when you wrote it down, always set by the app.

Both are stored in **UTC** as text like `2026-12-20T10:15:00.000000Z`, and the original
offset (`+05:30`) is kept beside it, so the app shows India time without guessing. A time
without a zone is refused, because "15:45" alone is ambiguous forever.

Two clocks let the app answer two different questions:

* "What did I decide in March?" filters by `occurred_at`.
* "What did I **know** in March?" filters by `recorded_at` (`journal.as_of`). A rewrite in
  June cannot change what you knew in March, because March's revision is still there.

This is how you will later check yourself fairly: compare a decision with what you
expected *at the time*, not with a version polished afterwards.

## Decisions and reviews

`lib decide` stores the options you considered, the one you chose, what you expect, and
when to look back. `lib review` attaches a later review to that decision. The schema
requires every review to point at an entry, and the code checks it is a decision.

## Evidence links

A revision can cite anchors with a relation: `supports`, `disputes`, `applies`, or
`inspired`. Links belong to one revision, because a rewrite may rely on different
evidence.

## Deleting

Deleting adds a **tombstone** (a row in `deletion`). Every list, history and `as_of`
query hides tombstoned entries. Tombstones are kept by ID so they can be reapplied after
restoring an old backup, so a restore never resurrects something you deleted.

## Your choices

* **Owner and model authorship** (done): each revision says whether you or a model wrote
  it. Phase 4 will never let a model write as you.
* **India time for display** (done), UTC for storage.

## Check yourself

1. You edit a thought in June that you first wrote in March. What does `as_of(April)` show?
2. Why are times without a zone refused?
3. Why do links belong to a revision rather than to the entry?

<details><summary>Answers</summary>

1. The March wording. The June revision was recorded after April, so it is not part of
   what you knew then.
2. "15:45" could be India, UTC or wherever you were travelling. Once stored, nobody can
   recover which; refusing it costs one keystroke now and saves a wrong history forever.
3. A rewrite may cite different evidence. Keeping links per revision preserves exactly
   which evidence each version relied on.
</details>
