# 0005. The study plan is an immutable snapshot, linked to evidence only by hand

* **Status:** accepted
* **Date:** 2026-12-20

## Context

The owner's 72-month plan lists 323 assignments and 1,440 concepts, each with a tier
(master, working, awareness). It will be revised over the years. Study activity must stay
attached to the version it happened under, and the plan must never be mistaken for
evidence about what a source contains.

## Decision

* Import each plan version as an immutable snapshot keyed by its document hash.
* Link assignments to works (optionally anchors) only through an explicit `plan_link`.
* Record study as append-only `study_event` rows tied to (snapshot, concept).
* Compute assignment state from links and events; store no status column.

## Alternatives considered

* **Mutable plan tables updated in place:** simpler, but a revision would silently rewrite
  what past study events referred to.
* **Auto-linking assignments to works by URL or title:** convenient, but guesses would
  become fake evidence.
* **Store `evidence_state` from the file and update it:** drifts from reality on delete.

## Consequences

* Two plan versions with renumbered concepts need a mapping step to carry progress over.
  That is deferred until a second version exists.
* Thoughts outside the plan stay in the journal; nothing forces them into its taxonomy.
