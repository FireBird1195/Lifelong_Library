# 0025. Old advice shows its year beside the sentence

Adds a section to `docs/concepts/23-answers-you-can-check.md`.

## Context

In the persona tests, Sofia asks "can baby sleep on tummy". Her library has a 2003 baby
book that says to lay a baby on the tummy, and a 2022 hospital leaflet that says always on
the back. With Qwen3 4B Instruct, the answer gave the right warning first, then "Lay your
baby down on the tummy with the head turned to one side, and you will find that naps last
longer. [2]", with no year. The year was in the Sources list below, but a tired parent
reads the sentence, not the list. The thinking model named both years; the instruct model
didn't.

## Options

1. **A prompt rule**: tell the model to name a source's year when sources disagree.
   Decision 0021 showed that each rule changes scores and has to be measured. And it
   would still depend on the model following it, which is the problem here.
2. **Show it ourselves**: the library knows each quote's year, so it can put the year
   beside the citation and warn when sources are far apart in time, whatever the model
   writes.

## Decision

Option 2. When a cited source is 10 or more years old (`catalogue.AGE_WORTH_SAYING`, the
same age at which search results say "23 years ago"), its citation reads `[2, 2003]`
instead of `[2]`. When the cited sources' years are 10 or more apart, a line above the
answer says which years and that advice can change in that time. A guessed year shows a
`?`. The library doesn't pick the newer source as right: it shows both with their years
(decision 0008).

The persona tests then found that a year at the end of a line isn't enough: the old
book's words still read as an order ("Lay your baby down on the tummy... [2, 2003]"), and
a tired parent may read only that line. So when the sources are 10 or more years apart, a
sentence that cites only the older ones starts with where it comes from: "From The
Settled Baby (2003): ...". It says "From", not "says", because the sentence is the
model's own words about the source, and a first version that said "says" put words in
the book's mouth ("The Settled Baby (2003) says: Some older advice suggests..."). The sentence itself, and its checks, are unchanged. And when every
cited source is 10 or more years old (a 2009 leaflet alone), the line above the answer
says how old the newest one is, in words that suit an old letter as well as old advice:
"If it gives advice, check that the advice is still current."

`Answer.citation()`, `Answer.age_note()` and `Answer.shown()` hold the rule, so the browser app can show it
the same way.

## Cost

None to the model: the prompt and the checks are unchanged, so the answer benchmark's
scores can't move. A source with no known year shows no year; `lib set wrk_... --published 2003` adds one.

## Revisit when

* A prompt rule about years is measured on the answer benchmark and helps on its own.
* People find the note too frequent in libraries with many old books.
