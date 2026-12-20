# 0009. One privacy gate before any model call; private by default

* **Status:** accepted (in force from Phase 2; nothing calls a model yet)
* **Date:** 2026-12-20

## Context

The journal will hold health results, money worries and grief. The library will later use
models: one on this machine, and perhaps a cloud model for harder questions. If each
future feature decided for itself what it may send, one forgotten check would send a
private note to a cloud service, and that cannot be taken back.

## Options

1. **Decide per feature** when it is built. Flexible; one mistake leaks.
2. **Ask every time** before sending. Safe at first; people learn to click "yes".
3. **One gate with stored levels**: every record carries a privacy level, the default
   allows no cloud use, and every model request must pass a single `privacy.check` that
   refuses the whole request if any item is not allowed.

## Decision

Option 3.

* Journal entries: `private` (default; a local model may read it, a cloud model may not),
  `sensitive` (no model at all), `cloud_permitted` (set only by you).
* Editions keep their levels from note 02: `private` (default), `link_only`,
  `cloud_permitted`, `public_demo`. A citation follows its edition.
* Unknown and deleted records are refused. A request is refused whole, never trimmed
  silently, so an answer never quietly lacks evidence you thought it had.
* Level changes are append-only, so you can see when something was opened up.

## Consequences

* Phase 4 must route every model call through `privacy.check`; a test there will fail any
  request built without it.
* Cloud features start with almost nothing to read. That is intended: opening up is a
  choice you make per entry or per edition.

## Revisit if

Levels need to depend on the destination's own guarantees (for example a cloud provider
with a contract that changes what is acceptable), or per-paragraph privacy is needed.
