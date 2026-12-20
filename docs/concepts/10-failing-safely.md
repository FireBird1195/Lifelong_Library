# 10. Failing safely on bad files

## The idea

Over a lifetime you will import thousands of files, and some will be broken: a download
that stopped halfway, a file that is really a web page saved as `.pdf`, a scan with one
damaged page, a disk that fills up. The rule for each is the same: **refuse plainly, or
import what can be read, and never leave a mess behind.**

## Three outcomes, never a fourth

| Outcome | Example | What you see |
| --- | --- | --- |
| Imported | A good book, or a bought e-book locked only against copying | `ready`, plus a note if it was copy-restricted |
| Imported in part | A scan with no text on some pages, or one page that fails to read | `partial`, with the page numbers as ranges (`1-5, 7`) |
| Refused | A damaged file, a file that needs a password, not enough disk space | One plain sentence saying why; nothing stored |

The fourth outcome, a Python traceback or a half-recorded book, is what the tests in
`tests/test_import_hardening.py` rule out.

## How "nothing stored" is guaranteed

The import order from note 03 still holds: copy the file, read it, then record everything
in one transaction. Two additions close the gaps:

1. **Check the space first.** Before copying, the free space must be at least twice the
   file plus 50 MB, because the copy, the database and the index all grow (the scale test
   in `docs/limits.md` measured the database at about 4 times the text).
2. **Undo the copy on refusal.** If reading fails, the copied file is deleted, unless an
   older record already uses those same bytes.

A crash (power cut, killed process) can still happen between the copy and the record. The
database stays intact, but the copied file has no record. `lib check` reports such files
and `lib clean` removes them. It only touches files that no record refers to *and* that
are over an hour old, because an import running right now holds its file for a moment
before recording it.

## Locked PDFs

PDF encryption comes in two kinds. A *user password* is needed to open the file at all; an
*owner password* only restricts printing or copying, and the file opens with an empty
password, which is what every PDF reader does. Many bought e-books use the second kind, so
the library opens them the same way and says so. A file that needs a real password is
refused: open it with the password once and save an unlocked copy.

## Pages that say little

A book's copyright page and table of contents repeat chapter titles and the publisher's
address, so they match many searches. Search recognises them by a narrow rule (two
different publishing marks, or most lines ending in a page number) and ranks them after the
real text. They stay searchable and are never hidden.

## Check yourself

1. Why is a file that fails to read deleted from the store, but only if no record uses it?
2. Why does `lib clean` skip files less than an hour old?
3. A contents page is the only page that contains your exact words. Where does it rank?

<details><summary>Answers</summary>

1. The same bytes may already belong to an edition you imported earlier, and deleting
   them would break that edition. Only a copy made for this failed import is removed.
2. An import in another window copies its file before recording it. Deleting a fresh file
   could pull it away mid-import.
3. After every page of real text that matches your words, even word-only matches, but it is
   still listed and marked "copyright or contents page".
</details>
