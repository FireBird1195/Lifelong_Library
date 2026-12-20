# 0002. Random IDs name records; hashes name bytes

* **Status:** accepted
* **Date:** 2026-12-20

## Context

The system must tell "same file" apart from "same record" for decades: re-imports must
not duplicate evidence, yet two editions of one book must be one work, and two identical
notes on different days must be two entries.

## Options

1. **Hash everything** (content-addressed records).
2. **Auto-increment integers** for everything.
3. **Random prefixed IDs for records, SHA-256 for bytes.**

## Decision

Option 3. Records get `uuid4` IDs with a readable prefix (`wrk_`, `ed_`, `rnd_`, `anc_`,
`ent_`, `rev_`). File contents are named by SHA-256.

## Why

* Hashing records makes identity depend on content, so fixing a typo in a title would
  create a "different" work, and identical notes would merge.
* Integers collide when merging two libraries or restoring a backup next to new data, and
  reveal counts in shared links.
* Prefixes make IDs self-describing in logs, URLs and bug reports.

## Consequences

IDs are long (36 to 40 characters). The CLI prints them for copy and paste; the viewer
will hide them behind links.
