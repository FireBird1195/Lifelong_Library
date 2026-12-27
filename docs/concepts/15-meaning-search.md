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
2. **The model runs on your machine.** Qwen3-Embedding-0.6B at full precision (about
   2.4 GB) run by ONNX Runtime. `lib meaning setup` downloads it once from a pinned
   revision and checks every file's hash; if the download stops, run it again and it
   carries on. Nothing you search is sent anywhere.
3. **Closeness is cosine similarity**, from -1 to 1 (for these vectors, 0 to 1 in
   practice). sqlite-vec computes it inside SQLite.
4. **Two rankings become one** by reciprocal rank fusion: each page scores
   1/(60 + its keyword rank) + 1/(60 + its meaning rank). Ranks are combined, not raw
   scores, because a BM25 score and a cosine are on scales that cannot be compared.
5. **Your exact words still come first.** A meaning match never outranks a page with your
   exact spelling, and it is labelled "similar meaning (0.62), none of your words", with
   no ready-made `lib pin` line: you choose which words to cite.
6. **A page found only by meaning must reach 0.50** similarity, chosen before measuring
   and measured again after the move to full precision: lower floors found a few more
   pages in the public books but, on real books, mostly returned pages for questions they
   do not cover (decision 0020).
7. **Just under 0.50, a second opinion.** A small reranker (ms-marco-MiniLM-L6-v2, 91 MB)
   reads the question and each of the 20 closest pages between 0.30 and 0.50 together,
   and a page counts if it scores at least 0.05. On the public books the right page
   reached the first six results more often (dev 0.82 to 0.86, 8 better, 0 worse,
   p = 0.008), with no more pages for questions the books don't cover. On the owner's
   books nothing changed (decision 0022). The pages still left out are kept as *weak*
   matches: `lib search` shows the closest when nothing else counts, so you know whether
   nothing was near or something nearly was.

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

These are the 8-bit model's numbers. With full precision (decision 0018) the same
questions score 0.805 on dev and 0.821 on the holdout, and the same on every computer.

The first version of this note had only 12 holdout questions, too few to show
significance. With 48 the holdout agrees with dev: the gain is very unlikely to be luck.

**On two real books** (bought, kept out of the repository) with 29 private questions:
MRR 0.13 with keywords, 0.57 with meaning (p < 0.001); the right page was in the top 10
for 92% of questions, and the 5 questions the books do not cover got no answer.

Honest caveats:

* **Paraphrases are still weak** (0.55). "Do not break the chain" does not find "never
  skip a day". Meaning search narrows the gap; it does not close it.
* **It sometimes finds something when the right answer is "nothing".** "ROW_NUMBER in
  pandas" reaches 0.71 against a page about SQL; right answers go as low as 0.28. No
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
| The 8-bit model (used until decision 0018) | 0.824 | 0.780 | about 0.1 s per search | replaced |
| Full-precision model in PyTorch | 0.798 (p = 0.23) | 0.821 (p = 0.53) | 4 times slower | no |
| Qwen3-Reranker-0.6B re-ordering the top 20 | 0.837 (p = 0.13) | 0.809 (p = 0.50) | 1 to 2 s per search | not yet |
| The same reranker dropping matches it rates under 0.5 | 0.762 (p = 0.002, worse) | 0.738 | as above | no |

The reranker helps a little in both splits, but not enough to rule out luck, and it costs
a second or two per search here. Tried again on a GPU (an RTX 4050 laptop): 74 ms per
search, holdout 0.738 to 0.762 (p = 0.50), dev unchanged. Still not kept.

## The same answers on every computer

The 8-bit model was replaced after its first run on a second computer. Same code, same
files, same library, different processor: the laptop scored 0.80 and 0.74 where the
development machine scored 0.83 and 0.78, and for three of five test questions the two
machines put a different page first. The 8-bit model does its arithmetic in whole
numbers, and how that is done depends on the processor's instructions. Full precision
gave the same top pages and the same scores, to three or four decimal places, on an Intel
CPU and on the laptop's NVIDIA GPU.

That matters more than a point of MRR: your library will outlive this computer, and its
vectors must mean the same thing on the next one. The cost is a bigger download (2.4 GB
instead of 0.6 GB) and slower indexing on a CPU (`docs/decisions/0018-full-precision-meaning.md`).

Two things keep it that way (`docs/decisions/0019-gpu-and-reference-check.md`):

* **A reference check.** The model's spec carries the vector of one fixed sentence, made
  on the reference machine. Before `lib meaning index` writes anything, it embeds that
  sentence and compares: below a cosine of 0.999 it stops. Full precision measured above
  0.99999 on every machine tried.
* **The GPU runs the same file.** With an NVIDIA GPU (`uv sync --extra gpu`), ONNX Runtime
  runs the same model on the GPU, 8 passages at a time: 138 a second on an RTX 4050
  laptop, against 5.5 on its CPU, with vectors equal to the CPU's (lowest cosine
  0.999999). Padding several texts to one length goes on the left, so each still ends at
  the last position, where the model writes its summary.

## Check yourself

1. You re-import the same book under a new file name with one extra preface page. How
   many passages does `lib meaning index` embed, and why?
2. Why does fusion add 1/(60 + rank) instead of adding the BM25 score to the cosine
   similarity?
3. A question about pandas gets a meaning-only match at 0.71 from a page about SQL. Why
   not raise the threshold to 0.75?
4. You index your library on a laptop and later move it to a new desktop. Why did the
   8-bit model make this a problem, when the benchmark score barely changed?

<details><summary>Answers</summary>

1. One, the preface. The other pages have the same text, so the same hash, and their
   vectors are already stored.
2. They are on different scales: BM25 grows with how often rare words appear and has no
   fixed range; cosine stays between -1 and 1. Adding them would let one swamp the other.
   Ranks are on the same scale for both.
3. Half the right answers on the benchmark score below 0.57, so a threshold of 0.75 would
   drop most real answers to remove one trap. Similarity alone cannot tell them apart; checking the
   quote against the question in the answer phase can.
4. The vectors stored on the laptop and the question embedded on the desktop would come
   from slightly different arithmetic, so the same question could put a different page
   first. A benchmark score is an average over many questions and hides that; comparing
   the top pages question by question on both machines shows it.
</details>
