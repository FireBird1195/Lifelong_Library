# 15. Meaning search: finding pages that use none of your words

## The idea

Keyword search finds pages that contain your words. Ask "how do I stop overspending?" and
a page that says "keep spending below what you earn" is missed if it never uses the word
"overspending". On the benchmark, keyword search scored **0** on every question written in
your own words.

Meaning search fixes that. A small model turns each passage into a list of 1,024 numbers,
a **vector**, so that passages about the same thing get similar vectors whatever words
they use. Your question gets a vector too, and the closest passages are found.

## How it works here

1. **One vector per distinct text.** Each passage's text has a SHA-256. Vectors are stored
   by (model name, text hash), so a reprint with the same pages is not embedded again, and
   vectors from two different models are never compared with each other.
2. **The model runs on your machine.** Qwen3-Embedding-0.6B, in an 8-bit version (about
   600 MB) run by ONNX Runtime. `lib meaning setup` downloads it once from a pinned
   revision and checks every file's hash. Nothing you search is sent anywhere.
3. **Closeness is cosine similarity**, from -1 to 1 (for these vectors, 0 to 1 in
   practice). sqlite-vec computes it inside SQLite.
4. **Two rankings become one** by reciprocal rank fusion: each page scores
   1/(60 + its keyword rank) + 1/(60 + its meaning rank). Ranks are combined, not raw
   scores, because a BM25 score and a cosine are on scales that cannot be compared.
5. **Your exact words still come first.** A meaning match never outranks a page with your
   exact spelling, and it is labelled "similar meaning (0.62), none of your words", with
   no ready-made `lib pin` line: you choose which words to cite.
6. **A page found only by meaning must reach 0.50** similarity, chosen before measuring.

## What the benchmark says

The public test set has seven invented books (47 pages) and 217 questions, written before
anything was measured on them. 48 are in the holdout, chosen by a hash of the question.

| Measure | Keywords only | Keywords + meaning |
| --- | --- | --- |
| Dev MRR, 147 scored questions | 0.46 | 0.82 (p < 0.001) |
| Holdout MRR, 42 scored questions | 0.51 | 0.78 (p = 0.001) |
| Questions in your own words (dev) | 0 | 0.81 |
| Paraphrases (dev) | 0 | 0.55 |
| Both sides of a disagreement (dev) | 0.33 | 0.63 |
| Exact words and phrases | 1.0 | 1.0 |
| Correctly finding nothing (dev, 22) | 1.0 | 0.91 |

The first version of this note had only 12 holdout questions, too few to show
significance. With 48 the holdout agrees with dev: the gain is very unlikely to be luck.

**On two real books** (bought, kept out of the repository) with 29 private questions:
MRR 0.13 with keywords, 0.57 with meaning (p < 0.001); the right page was in the top 10
for 92% of questions, and the 5 questions the books do not cover got no answer.

Honest caveats:

* **Paraphrases are still weak** (0.55). "Do not break the chain" does not find "never
  skip a day". Meaning search narrows the gap; it does not close it.
* **It sometimes finds something when the right answer is "nothing".** "ROW_NUMBER in
  pandas" reached 0.59 against a page about SQL; right answers go as low as 0.51. No
  threshold separates them, so the answer phase must check each quote, and say "your
  library does not cover this" when none supports the answer.
* **I wrote both the books and the questions.** Your own questions on your own books are
  the stronger test: `lib eval add`.
* **One holdout question was looked at.** `EXPLAIN` ranked second behind "explain away"
  in prose, which led to a new rule: when you type capitals,
  pages with those capitals come first. That question no longer counts as unseen.

## Tried and not kept

The rule is: keep a change only if the benchmark shows it helps.

| Tried (217 questions) | Dev MRR | Holdout MRR | Cost on a 4-core CPU | Kept? |
| --- | --- | --- | --- | --- |
| The 8-bit model (current) | 0.824 | 0.780 | about 0.1 s per search | yes |
| Full-precision model in PyTorch | 0.798 (p = 0.23) | 0.821 (p = 0.53) | 4 times slower | no |
| Qwen3-Reranker-0.6B re-ordering the top 20 | 0.837 (p = 0.13) | 0.809 (p = 0.50) | 1 to 2 s per search | not yet |
| The same reranker dropping matches it rates under 0.5 | 0.762 (p = 0.002, worse) | 0.738 | as above | no |

The reranker helps a little in both splits, but not enough to rule out luck, and it costs
a second or two per search here. Worth trying again on a GPU, where it should take a
fraction of that.

## Check yourself

1. You re-import the same book under a new file name with one extra preface page. How
   many passages does `lib meaning index` embed, and why?
2. Why does fusion add 1/(60 + rank) instead of adding the BM25 score to the cosine
   similarity?
3. A question about pandas gets a meaning-only match at 0.59 from a page about SQL. Why
   not raise the threshold to 0.60?

<details><summary>Answers</summary>

1. One, the preface. The other pages have the same text, so the same hash, and their
   vectors are already stored.
2. They are on different scales: BM25 grows with how often rare words appear and has no
   fixed range; cosine stays between -1 and 1. Adding them would let one swamp the other.
   Ranks are on the same scale for both.
3. Right answers on the benchmark go as low as 0.51, so a threshold of 0.60 would drop
   real answers to remove one trap. Similarity alone cannot tell them apart; checking the
   quote against the question in the answer phase can.
</details>
