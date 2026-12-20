# 02. Data model and identity

## The idea

A lifelong system must answer "is this the same thing?" correctly for decades. There are
two different kinds of sameness, and mixing them up is the most common design bug in
personal knowledge tools:

* **Same bytes.** Two files with identical contents are the same file. We name bytes by
  their **SHA-256 hash**: a 64-character fingerprint that changes completely if one bit
  changes. Same hash, same bytes, stored once.
* **Same record.** Two editions of one book are different files but one *work*. Two
  identical thoughts written on different days are two *entries*. Records get **random
  IDs** (`wrk_…`, `ed_…`, `ent_…`), because their identity is a decision, not a property
  of their content.

## The layers

```
work        "Designing Data-Intensive Applications" (the idea of the book)
 └ edition  the 2017 PDF you own              -> points at one blob (the bytes)
    └ rendition  pypdf 7.4.2 parse of it      -> a parse can be redone; old ones stay
       └ block   page 2's text                -> immutable
          └ anchor  "exact quote" at offsets 37-90 of that block
```

Why a separate *rendition*? Parsers improve. When we switch some PDFs to Docling later,
it creates a new rendition beside the old one. Search moves to the new one; every old
citation still points at the block it was made on, which never changes.

Why `active_rendition`? Each work has exactly one edition and rendition that search uses.
Importing a new edition switches it. Old editions are kept, not replaced.

## In this code

* `src/lifelong/migrations/0001_archive.sql`: every table, with `STRICT` typing (SQLite
  refuses a word where a number belongs) and `CHECK` rules (a privacy class must be one of
  four values; a review must point at a decision).
* `src/lifelong/ids.py`: random IDs with readable prefixes.
* `src/lifelong/blobs.py`: the hash-named file store.

## Your choices

* **Random IDs for records, hashes for bytes** (recommended, done; see
  `docs/decisions/0002-random-ids-and-hashes.md`).
* **Privacy classes from day one** (done): `private`, `link_only`, `cloud_permitted`,
  `public_demo`. Every edition defaults to `private`. Later, cloud features will refuse
  anything not marked `cloud_permitted`.

## Check yourself

1. You import the same PDF from two different folders. How many blobs and editions exist?
2. Why not use the file's hash as the edition's ID?
3. A better parser arrives. What happens to a citation you made last year?

<details><summary>Answers</summary>

1. One blob and one edition. The second import finds the same hash in a live edition and
   reports "reused".
2. Because an edition is a record about a work, and the same bytes could legitimately
   belong to a different work later (or be deleted and re-added). Hashes answer "same
   bytes?", IDs answer "same record?". Mixing them breaks one question or the other.
3. Nothing. The new parse is a new rendition with new blocks. The old block, and the anchor
   on it, are immutable and still resolve.
</details>
