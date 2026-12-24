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

On the public test set (18 pages, 57 questions):

| Measure | Keywords only | Keywords + meaning |
| --- | --- | --- |
| Dev MRR, 45 questions | 0.58 | 0.94 (p < 0.001) |
| Questions in your own words | 0 | 0.92 |
| Paraphrases | 0 | 0.83 |
| Exact words and phrases | 1.0 | 1.0 |
| Correctly finding nothing | 1.0 | 0.71 |
| Holdout MRR, 12 questions | 0.75 | 0.88 (p = 0.5) |
| Slowest 5% of searches | under 1 ms | about 43 ms |

Two honest caveats:

* **It sometimes finds something when the right answer is "nothing".** "ROW_NUMBER in
  pandas" reached 0.59 against a page about SQL; right answers go as low as 0.51. No
  threshold separates them, so the answer phase must check each quote, and say "your
  library does not cover this" when none supports the answer.
* **The holdout is small.** Twelve questions cannot show significance. It improved and
  broke nothing, which is why meaning search is kept; the benchmark must grow to settle
  it.

## Tried and not kept

The rule is: keep a change only if the benchmark shows it helps.

| Tried | Dev MRR | Holdout MRR | Cost | Kept? |
| --- | --- | --- | --- | --- |
| The 8-bit model (current) | 0.944 | 0.875 | 43 ms per search | yes |
| Full-precision model in PyTorch | 0.922 | 0.833 | 6 times slower on a CPU | no |
| Qwen3-Reranker-0.6B re-ordering the top 20 | 0.956 | 0.917 | about 1 s per search on a CPU | not yet |
| The same reranker dropping matches it rates under 0.5 | 0.867 | 0.917 | as above | no |

The reranker moved one question up in each split (p = 1.0), and did not fix finding
nothing either. It is worth trying again when the benchmark is larger and on a GPU.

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
