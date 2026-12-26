# 0019. Indexing on a GPU, and a reference check on every computer

## Context

Full precision (decision 0018) made vectors the same on every computer, but indexing on a
CPU slowed down: 5.5 passages a second on the owner's laptop (AMD Ryzen 7 7735HS), against
15.5 with the 8-bit model. A library of a few hundred books would take days to index.

Decision 0018 also left a rule open: a GPU path must reproduce the CPU's vectors before it
may write vectors under the same model name. That rule should hold on any computer, not
only for a GPU: the 8-bit model showed that a processor alone can change the vectors.

## Options

Measured on the owner's laptop (RTX 4050 Laptop GPU, 6 GB), the 47 benchmark passages:

| Path | Passages a second | Same vectors as the CPU | Extra install |
| --- | ---: | --- | --- |
| ONNX Runtime, CPU (full precision) | 5.5 | (reference) | none |
| ONNX Runtime, GPU, one at a time | 54.1 | lowest cosine 0.999999 | about 1.6 GB of CUDA 13 libraries |
| ONNX Runtime, GPU, 8 at a time | 138.3 | as above | as above |
| ONNX Runtime, GPU, 16 or 32 at a time | 132.1, 116.8 | as above | as above |
| PyTorch, GPU, 16-bit, 32 at a time | 273.3 | close: matched to 3 or 4 decimal places | PyTorch with its own CUDA libraries, plus a second copy of the model in PyTorch's format |

PyTorch is twice as fast, but it needs a second copy of the model in another format and a
large dependency, and its 16-bit arithmetic is close to, not the same as, the CPU's. ONNX
Runtime's GPU build runs the very file the CPU runs.

## Decision

* **A `gpu` extra** (`uv sync --extra gpu`): ONNX Runtime's GPU build with the CUDA 13
  and cuDNN libraries as Python packages, so nothing else has to be installed beyond an
  NVIDIA driver. Both extras provide the `onnxruntime` module, so `gpu` replaces
  `meaning` (a declared uv conflict); CI installs `meaning`.
* **`Embedder(device="auto")`** uses the GPU when ONNX Runtime can load it and the CPU
  otherwise; `--device cpu` or `--device gpu` on `lib meaning index` forces one. On a GPU,
  passages go 8 at a time, padded on the left so each text ends at the position the model
  reads its summary from; on a CPU, batching measured no faster, so one at a time.
  Searching stays on the CPU: starting the GPU takes longer than embedding one question.
* **A reference check.** `QWEN3_FULL` carries the vector of one fixed sentence, made on the
  reference machine and stored in 1-byte numbers. `lib meaning setup` and `lib meaning
  index` embed that sentence first and refuse to write anything if the cosine is below
  0.999. Full precision measured above 0.99999 on every machine tried, CPU and GPU. The
  8-bit model has no reference: its vectors change with the processor, so there is no
  single right answer to compare with.

Run end to end on the laptop, `lib meaning index` chose the GPU by itself, passed the check
(0.99997 on the GPU and on the CPU), and embedded at 131.7 passages a second. The benchmark
scores stayed at 0.805 (dev) and 0.821 (holdout).

## Consequences

* With a GPU, a 300-page book (about 1,500 passages) indexes in about 11 seconds instead
  of about 4 minutes on the laptop's CPU.
* A computer whose vectors drift (a new ONNX Runtime, an unusual processor, a broken GPU
  driver) is stopped before it can mix vectors into a library, with a message that says
  so and suggests `--device cpu`.
* The GPU install is about 1.6 GB more on disk.

## Revisit when

* A model update or an ONNX Runtime update changes the reference vector: it then needs a
  new model name, so the stored vectors are rebuilt rather than mixed.
* PyTorch or another runtime can match the reference within 0.999 and is meaningfully
  faster.
