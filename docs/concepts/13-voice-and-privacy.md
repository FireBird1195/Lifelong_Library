# 13. Whose view, and who may read it

## The idea

Two facts change how a piece of evidence may be used, and neither is in the text itself:

1. **Whose view a quote is.** "A house is your biggest asset" may be the sentence a book
   spends a chapter arguing against. Cite it as the author's advice and you have reversed
   the book.
2. **Who may read a note.** A journal entry about a blood test or a debt should never
   reach a cloud model unless you decide it may.

Both are stored the same way as catalogue facts (note 11): append-only, with a source and
a history.

## Voice on citations

Each citation (anchor, note 04) can carry a voice:

| Voice | Means |
| --- | --- |
| `author` | the author's own view |
| `opposing` | a view the author argues against |
| `reported` | quoted or reported without taking a side |
| `character` | a character, interviewee or other speaker |
| `hypothetical` | an example or a what-if |

Set it when you pin (`lib pin ed_... 41 "..." --voice opposing`) or later
(`lib voice anc_... author`). `lib open` shows it, and so does `lib show` beside each
citation a journal entry links to. A citation without a voice says "not set, so do not
assume it is the author's view": the safe default is to claim nothing.

Later, a model may *suggest* a voice (source `model`); yours always wins, however much
newer the suggestion is.

## Privacy on journal entries

| Level | A model on this machine | A cloud model |
| --- | --- | --- |
| `private` (default) | may read it | never |
| `sensitive` | never | never |
| `cloud_permitted` | may read it | may read it |

Write with `--privacy sensitive` (`lib think`, `lib believe`, `lib decide`) or change it
later with `lib privacy ent_... sensitive`. `lib journal` tags entries that are not
`private`, and `lib show` lists every change with its date.

## One gate

Nothing calls a model yet. The rule exists first, tested, so the first feature that could
send something cannot forget it (`docs/decisions/0009-privacy-gate.md`):

* Every model request must pass `privacy.check(conn, ids, "local_model" | "cloud_model")`.
* It refuses the **whole** request if any item is not allowed, naming the items.
* Unknown and deleted records are always refused. A citation follows its edition's
  level, and editions are `private` by default.

## Check yourself

1. You pin a quote and never set its voice. A later answer wants to say "the author
   recommends this". What should it do?
2. Why is a request with one private item refused whole instead of sent without it?
3. A model suggests `author` for a citation you marked `opposing` last year. Which wins?

<details><summary>Answers</summary>

1. Not claim it. An unset voice means unknown, so the answer may quote the passage but
   must not attribute the view to the author until you set the voice.
2. Dropping it silently would produce an answer that looks complete but lacks evidence you
   expected it to use. A refusal tells you, and you decide whether to open the item up.
3. Yours. A model's suggestion never outranks your own judgement, whatever its date.
</details>
