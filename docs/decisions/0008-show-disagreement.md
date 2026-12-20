# 0008. When sources disagree, show the disagreement; never average it

* **Status:** accepted (a requirement for Phase 4, tested from Phase 2)
* **Date:** 2026-12-20

## Context

The library exists to turn many sources into a viewpoint you can defend. Sources often
disagree, and on life questions ("how should I earn money?") the disagreement is the most
useful thing to see. A model asked to answer from two opposing pages tends to blend them
into one smooth answer ("balance investing and working harder"). That answer sounds
reasonable, is supported by neither source, and hides the choice you actually have to
make. A search that finds only one side does the same damage earlier: one book quietly
becomes the truth.

## Options

1. **One synthesised answer**, citing both sources. Easy to read; misattributes a blend.
2. **Pick the "best" source** by some score. Hides the other side; the score is a guess.
3. **Show each position separately**, each with its own citations, say plainly that they
   disagree, and say what the disagreement seems to depend on, if the sources say so.

## Decision

Option 3, as a hard requirement for the answer phase (Phase 4):

* An answer that draws on sources that disagree must say so, and present each position
  with the citations that support it. It must not merge them into one recommendation.
* Every sentence in an answer must be supported by the citations attached to it; a
  sentence no single source supports (the typical "average") fails verification.
* What decides between the positions is left to the owner, and their decision can be
  recorded in the journal with both sides cited.

How it is shown: **side by side**, one column per position, so the two can be read
against each other at a glance:

* Each column has the position in one plain sentence, the exact quotes that support it,
  and their citations (work, edition, page), each one openable.
* Columns are in a fixed order (by source), not in the order the model prefers, and look
  the same: neither side is styled as the winner.
* Points the sources agree on go in one line above the columns, so the columns hold only
  the disagreement. If the sources say what the disagreement depends on (your income, your
  age, your risk), that goes in a line below.
* On a narrow screen the columns stack, each keeping its heading.

The search command already does the retrieval half today: `lib search "..." --side-by-side`
puts the best page from each work in columns, with a pin command for each, and says that
the library does not pick a winner.

It is tested from now on, in two layers:

1. **Retrieval (Phase 2, now):** `conflict` benchmark questions name one page per side and
   count as found only when every side is retrieved. The public set includes two invented
   books that disagree on earning money.
2. **Answers (Phase 4):** the answer benchmark will reuse the conflict questions and fail
   an answer that omits a side, merges the sides, or attributes a claim to the wrong source.

## Consequences

* Answers to contested questions will be longer and less tidy than a chatbot's. That is
  the point: the owner sees the choice instead of a confident blend.
* Retrieval must reserve room for diversity: if ten passages from one book outrank the
  other book entirely, the other side is lost. Phase 3 ranking changes will be checked on
  conflict questions before they are kept.
