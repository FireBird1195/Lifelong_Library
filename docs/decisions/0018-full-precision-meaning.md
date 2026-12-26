# 0018. Full precision for meaning search

Supersedes the model choice in `docs/concepts/15-meaning-search.md` (the 8-bit model).

## Context

Meaning search ran Qwen3-Embedding-0.6B in an 8-bit version (`model_int8.onnx`, 0.6 GB):
small, and twice as fast on a CPU as full precision. The first run on the owner's laptop
(AMD Ryzen 7 7735HS, RTX 4050 Laptop GPU) scored lower on the public benchmark than the
development machine (an Intel Xeon) running the same code, files and library:

| Machine, model | Dev MRR | Holdout MRR |
| --- | ---: | ---: |
| Intel Xeon, 8-bit | 0.827 | 0.780 |
| AMD Ryzen, 8-bit | 0.803 | 0.738 |

Exact and keyword questions scored 1.0 on both; only questions answered by meaning
differed. A fingerprint (five questions against the 47 benchmark passages, the first four
numbers of each question's vector and its top three passages with their scores) showed
why: the two machines' 8-bit vectors differ, and the top passage changed for 3 of the 5
questions. The 8-bit model's integer arithmetic takes a different path on each processor
(the Xeon has AVX-512 VNNI instructions; the Ryzen has AVX2 only). On the Xeon, the 8-bit
vectors are also far from the model's own: cosine 0.87 on average with the full-precision
vectors of the same passages.

A library is meant to last decades and move between computers. With the 8-bit model, the
vectors stored on one computer and the question embedded on the next come from slightly
different models, and the ranking shifts with the hardware.

## Options

Measured on the 47 benchmark passages and the 217 public questions.

| Model | Size | Same vectors on both machines | Dev MRR | Holdout MRR | CPU speed (4 cores) |
| --- | ---: | --- | ---: | ---: | ---: |
| 8-bit (`model_int8.onnx`) | 0.6 GB | no | 0.803 to 0.827 | 0.738 to 0.780 | 17.9 passages/s |
| 8-bit, unsigned (`model_uint8.onnx`) | 0.6 GB | not tested | 0.828 | 0.767 | 8.2 passages/s |
| Full precision (`model.onnx`) | 2.4 GB | yes | 0.805 | 0.821 | 7.7 passages/s |

The full-precision fingerprint was identical, to three or four decimal places, between
ONNX Runtime on the Xeon's CPU and PyTorch on the laptop's GPU (in both 32-bit and 16-bit
floats). The unsigned 8-bit model is no faster than full precision on this CPU and still
an approximation. Batching passages (4, 8 or 16 at a time) did not speed up full
precision on the CPU (7.4 to 8.4 passages/s).

Full precision scored higher on the holdout than the laptop's 8-bit run (0.738 to 0.821),
but with 42 questions that is not proven (p = 0.17). On the owner's real books
(6,772 passages, 61 private questions; the CPU of the development machine), full
precision was no worse: MRR 0.529 to 0.551 (p = 0.59), and 0.546 to 0.553 (p = 0.94) on
the 17 questions about Kindle books. Hit@1 rose (0.377 to 0.443), Hit@10 fell slightly
(0.820 to 0.803). Neither change is beyond chance.

Also re-tested on the laptop's GPU, and not kept:

* **Qwen3-Reranker-0.6B re-ordering the top 20** (16-bit, on the GPU): holdout 0.738 to
  0.762 (p = 0.50), dev unchanged; 74 ms per search. Still no evidence it helps.

## Decision

* **Full precision is the default** (`meaning.QWEN3_FULL`): the same pinned revision and
  tokenizer, `onnx/model.onnx` with its weights in `onnx/model.onnx_data`, each checked by
  SHA-256. Vectors carry a new model name (`qwen3-embedding-0.6b-fp32@c25a394`), so they
  are never mixed with 8-bit ones; `lib meaning index` embeds every passage again once and
  removes the old vectors. Storage stays 1 byte per number (decision 0017): that rounding
  is the same on every machine.
* **Downloads resume.** 2.4 GB takes half an hour on a slow connection, so an interrupted
  `lib meaning setup` carries on from its `.partial` file (an HTTP Range request) instead of
  starting again, and it checks the free space first.
* The 8-bit spec stays in the code (`meaning.QWEN3_INT8`), so old libraries and tests can
  name it, but nothing uses it by default.

## Consequences

* The download is 2.4 GB instead of 0.6 GB, and the model needs about 2.5 GB of memory
  while it runs.
* Indexing on a CPU is about 2.3 times slower. On real book text and 4 cores: about 0.29 s
  per passage instead of 0.13 s, so a 300-page book (about 1,500 passages) takes about 7
  minutes and 100 books about 12 hours, once. Searching embeds one question.
* A GPU indexes about 18 times faster than the CPU (273 passages a second measured with
  PyTorch on an RTX 4050 Laptop GPU) and gives the same vectors. Using it from the library
  is a separate, optional step: ONNX Runtime's GPU build needs CUDA 13, which the PyTorch
  build used for this test does not ship, so the GPU path needs its own measured setup.
* A library indexed on one computer now searches the same on the next.

## Revisit when

* A GPU path is added: it must reproduce the CPU fingerprint before it may write vectors
  under the same model name.
* A smaller model gives the same vectors on every processor and scores at least as well.
