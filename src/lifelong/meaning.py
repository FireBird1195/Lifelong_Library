"""Meaning search: find passages that say what you mean in other words.

Keyword search finds "sunk cost" only on pages that contain those words. A question like
"should I keep going because I already invested so much?" shares no words with the page
that answers it. An *embedding model* turns each passage, and your question, into a list
of 1,024 numbers (a vector) placed so that texts with similar meaning sit close together.
Search then looks for the passages closest to the question.

How it fits the rest of the library:

* **Local and private.** The model (Qwen3-Embedding-0.6B, Apache-2.0, full precision,
  about 2.4 GB) runs on this machine through ONNX Runtime, without PyTorch. Nothing is
  sent anywhere. ``lib meaning setup`` downloads it once from a pinned revision and checks
  every file's SHA-256.
* **The same answers on any computer.** The 8-bit version of the model is a quarter of
  the size, but its arithmetic depends on the processor: on two machines it ranked
  different pages first for 3 of 5 test questions. Full precision gave the same top
  pages and scores on an Intel CPU and on a laptop's NVIDIA GPU, so a library indexed on
  one computer searches correctly on the next (``docs/decisions/0018-full-precision-meaning.md``).
* **Disposable.** Vectors live in the ``embedding`` table, keyed by the SHA-256 of the
  passage text and the model's name. Deleting them loses nothing; a keyword-index rebuild
  reuses them, and a new model gets its own rows.
* **Optional.** It needs the ``meaning`` extra (``uv sync --extra meaning``). Without it,
  or before ``lib meaning index``, search is keyword search exactly as before.
* **Exact search.** sqlite-vec compares the question with every stored vector inside
  SQLite, about 70 ms per 30,000 passages (``docs/limits.md``).
* **Small.** Each number is stored in one byte instead of four (``to_int8``), which keeps
  the same results almost everywhere (``docs/decisions/0017-smaller-database.md``).

How results are combined is in ``search.py`` (reciprocal rank fusion); whether it helps
is decided by the benchmark, not by this docstring (``docs/concepts/15-meaning-search.md``).
"""

import base64
import hashlib
import shutil
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

DIMS = 1024
# Qwen3-Embedding is trained to read a one-line task description before each question.
QUERY_PREFIX = (
    "Instruct: Given a question or phrase, retrieve passages from books that answer or "
    "discuss it\nQuery:"
)
MAX_TOKENS = 512  # a passage is about 600 characters, well under this
BATCH_COMMIT = 64  # passages embedded per transaction while indexing


@dataclass(frozen=True)
class ModelSpec:
    name: str  # stored with every vector, so a model change never mixes vectors
    repo: str
    revision: str  # a commit: files at a commit never change
    files: dict  # path in the repo -> SHA-256
    onnx: str  # the file ONNX Runtime opens; its weights may sit in a file beside it
    download_bytes: int  # all files together, for the free-space check
    check: str = ""  # CHECK_TEXT's vector from a reference machine, 1-byte numbers, base64


QWEN3_INT8 = ModelSpec(
    name="qwen3-embedding-0.6b-int8@c25a394",
    repo="onnx-community/Qwen3-Embedding-0.6B-ONNX",
    revision="c25a394dd583836952667c12f008335071b3f43d",
    files={
        "config.json": "66a10929782f3c9a3cd5dec90e2a95c60e05736134a63cd54479eeae80bed175",
        "tokenizer.json": "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
        "tokenizer_config.json": (
            "977648852447cb6587327ff3205b0a84cf2fc9f05621d6c8e88a497caafab2e1"
        ),
        "onnx/model_int8.onnx": (
            "6d0ea863f78b4a84afa3c7fcba1ec341572b5e28121aef77b7092b1dfdf679c7"
        ),
    },
    onnx="onnx/model_int8.onnx",
    download_bytes=625_000_000,
)
# A sentence embedded once on the reference machine (ONNX Runtime 1.32, Intel CPU). Any
# computer, CPU or GPU, must reproduce its vector before it writes vectors under this
# model's name, so a library never mixes vectors that mean slightly different things.
CHECK_TEXT = "Keep spending below what you earn, and invest the difference every month."
CHECK_MIN = 0.999  # cosine; full precision on another machine measured above 0.9999
FULL_CHECK = (
    "rPL3/VLEJgriLeVNQfjM++24DQqn0Lka4uD1PgeCuAzMBsvz0Occ7tzREykIEx3rQTHl1uwAFdTa7hXJshnE"
    "DQJRHFCv7/EjCwPvIQyz9/X2A/MdIyU32MQb4jPdFeDXALDqBewZ9uC/Eq32KCLRJtg/3+v43cnL6CoT+AP/"
    "reMf8tkPAt8T6xoNCQkH7ujjLBf5DgtK8wgs5xcyAggrAxP5ENH0D9T/mukJFRcHAdrEDQH/EeML7PbdFxvp"
    "/R//Ke0RyfvtEdTXATIV9dJa9uLHAx4EPfMR7jETFzkV8ADz4gPsBRUC383sTuENAyrFIeoLCtPt7wHXYzOp"
    "0vwFD/T/7hUb7P876AX3TvvdJgUfEAfg8zsKWAjs/jANHOMi1vo1468C4yL4cwoYABHkFvEKy+X4t3EV+yPq"
    "Ce0w2Bn0EfTP6Q4P+QIaDAgI+/QrCvBH+NggF83qvagk7gv88v32FdnN+NkOF9Ml7M0z7fYxBZrlrEJiHO3H"
    "+zg95/Y1EMkUxuf2Cc0XtSIyyVbo9AC4tezx+A7y3usqAcLM3cgR5gU5LUDV/P2+9Lryfz5AyiP37yHMFhAJ"
    "Ev8sD/4IABInEM4kCPX50/gd5dLwU+AAG+nz/Qf3JEEF+hH6/+TuyAPhvDQLOvrQCxcX/eUx3vvqtvTz2d3y"
    "9jP91PYP6ODT6ha17gn9RykXFfgCQeUOTCcn5jXVHiQZwx4YHdjGpQ4XzQf4KvPRL9fNLUoKH+f2LCgM9xf3"
    "Dgj/E9Tn3QrHNQof8vnU6PLp8BLtCBzw2doYMBjcBSck7hk5+Q4mzu7T4fP97Q/jAeP53cvZwQfpFxAZ+fPw"
    "s/PRL/HkDN3l7gwL/PAUKxAqI/0xDAQEOfoJDfnVB8QD67fXAh0h6RS+4u4EH+f/8AnEIO3tEez78yvztwIv"
    "/BDf8Qon2tX+ABUZK87i1boUO9QSAh0B5RznRPU4HvgKLcJY5hXfMQIj6WgsGxkZENf2JAUNzAwNJ+E1KPfz"
    "8gEHVf/3AvMU8BHZJC3zCfb4FQxAH87Z8scgAP0n8Bn6VSTr6xnz+8wm7u4NC/r+DfvoFxT7DxrOC+j4JCYH"
    "BQgMAwQxzP/9AhIuBhrUGQIB+A839CDe+fQQRjQXFvviw+rHKBMB6+X51+HY5BgNAvD48vgRL9P67t1JKdQh"
    "6dGiDBcF9NjOAy/yq9Dl3yq+Hicg6P/rLPXgH85ICfEP3BgKM/QBCiz89Oz05LYq6f8MAfbqI+nT6hH+FRT0"
    "/BLcSf3n7yUXHr3U4P777Aw7FAvaDw0P6+T56DAQCRIV6g4V2xQPV+T17eLUZBz1B/MiAvz0+BX5/Sg139c8"
    "JQP68+oU3Qj19v8S5+fs2g=="
)
# Full precision: the same weights as the model's own release, so its vectors do not
# depend on the processor. The graph file is small; the weights are in model.onnx_data.
QWEN3_FULL = ModelSpec(
    name="qwen3-embedding-0.6b-fp32@c25a394",
    repo=QWEN3_INT8.repo,
    revision=QWEN3_INT8.revision,
    files={
        "config.json": QWEN3_INT8.files["config.json"],
        "tokenizer.json": QWEN3_INT8.files["tokenizer.json"],
        "tokenizer_config.json": QWEN3_INT8.files["tokenizer_config.json"],
        "onnx/model.onnx": "bf27b2f3f9ef9c32ca337d75b361fa99439deaeaefe82e4701b2dbd8439197cc",
        "onnx/model.onnx_data": (
            "f0a61604465929a27e68aa6217c8c89ec6186572f0209fdb7711adda48a9b9a9"
        ),
    },
    onnx="onnx/model.onnx",
    download_bytes=2_412_000_000,
    check=FULL_CHECK,
)
DEFAULT_MODEL = QWEN3_FULL
# A second opinion for pages just under the closeness cut-off (search.py). A cross-encoder
# reads the question and the page together and says how well the page answers it, which
# a distance between two vectors cannot. Small (23 million numbers, 91 MB, Apache-2.0)
# and quick on a CPU: about 0.1 s per search (docs/decisions/0022-rescue-close-pages.md).
RERANKER = ModelSpec(
    name="ms-marco-minilm-l6-v2@233902d",
    repo="cross-encoder/ms-marco-MiniLM-L6-v2",
    revision="233902d25c440f23af6f7d6e94d2946bac0bee0a",
    files={
        "config.json": "380e02c93f431831be65d99a4e7e5f67c133985bf2e77d9d4eba46847190bacc",
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        "onnx/model.onnx": "5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a",
    },
    onnx="onnx/model.onnx",
    download_bytes=92_000_000,
)
RERANK_CHARS = 2_500  # of the page; the model reads at most 512 tokens of question and page
SPACE_MARGIN = 200_000_000  # left free after a download, for the index that follows


class MeaningUnavailable(RuntimeError):
    """The optional parts for meaning search are not installed or not downloaded."""


def model_dir(home: Path, spec: ModelSpec = DEFAULT_MODEL) -> Path:
    return Path(home) / "models" / spec.name.replace("@", "-")


def _fetch(spec: ModelSpec, name: str, target: Path, expected: str, progress) -> None:
    """Download one file into ``target``, resuming a ``.partial`` left by an earlier try."""
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{spec.repo}/resolve/{spec.revision}/{name}"
    partial = target.with_name(target.name + ".partial")
    start = partial.stat().st_size if partial.is_file() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-"} if start else {})
    progress(f"downloading {name}" + (f", from {start / 1e6:.0f} MB" if start else "") + " ...")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            resumed = start and response.status == 206
            with partial.open("ab" if resumed else "wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
    except urllib.error.HTTPError as exc:
        if exc.code != 416:  # 416: the partial file is already whole
            raise MeaningUnavailable(f"could not download {name}: {exc}") from exc
    except OSError as exc:
        raise MeaningUnavailable(
            f"the download of {name} stopped ({exc}); run it again to carry on"
        ) from exc
    if _sha256(partial) != expected:
        partial.unlink()
        raise MeaningUnavailable(f"{name} did not match its checksum; try again")
    partial.replace(target)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def missing_files(folder: Path, spec: ModelSpec = DEFAULT_MODEL) -> list[str]:
    return [name for name in spec.files if not (folder / name).is_file()]


def download(home: Path, spec: ModelSpec = DEFAULT_MODEL, *, progress=print) -> Path:
    """Fetch the model files from the pinned revision and check each SHA-256.

    A file is written under a temporary name and renamed only once its hash matches, so
    an interrupted download never leaves a file that looks complete. Run it again after an
    interruption and it carries on from where the temporary file stopped: the weights are
    2 GB, which takes half an hour on a slow connection.
    """
    folder = model_dir(home, spec)
    folder.mkdir(parents=True, exist_ok=True)
    wanted = [
        name
        for name, expected in spec.files.items()
        if not ((folder / name).is_file() and _sha256(folder / name) == expected)
    ]
    have = sum(
        (folder / name).with_name(Path(name).name + ".partial").stat().st_size
        for name in wanted
        if (folder / name).with_name(Path(name).name + ".partial").is_file()
    )
    need = max(spec.download_bytes - have, 0) + SPACE_MARGIN if wanted else 0
    free = shutil.disk_usage(folder).free
    if need > free:
        raise MeaningUnavailable(
            f"the model needs {need / 1e9:.1f} GB free and {folder.anchor or folder} has "
            f"{free / 1e9:.1f} GB; free some space and run it again"
        )
    for name in wanted:
        _fetch(spec, name, folder / name, spec.files[name], progress)
    return folder


def gpu_support() -> str:
    """Whether indexing can use an NVIDIA GPU, in words."""
    try:
        import onnxruntime as ort
    except ImportError:
        return "not installed (meaning search is not installed either)"
    if "CUDAExecutionProvider" in ort.get_available_providers():
        return "installed; lib meaning index uses it when the GPU loads"
    return "not installed; with an NVIDIA GPU: uv sync --extra gpu (instead of --extra meaning)"


class Embedder:
    """Turns text into unit-length vectors with an ONNX embedding model.

    ``device`` is "cpu", "gpu" or "auto". "auto" uses an NVIDIA GPU when ONNX Runtime's
    GPU build is installed (``uv sync --extra gpu``) and can load it, else the CPU. On a GPU
    passages are embedded several at a time; on a CPU that measured no faster, so one at a
    time. Either way the vectors are the same (``check``).
    """

    reranker = None  # set by the caller to rescue pages just under the cut-off (search.py)
    GPU_BATCH = 8  # fastest on an RTX 4050 laptop: 138 passages a second (16: 132, 32: 117)

    def __init__(self, folder: Path, spec: ModelSpec = DEFAULT_MODEL, device: str = "auto"):
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise MeaningUnavailable(
                "meaning search needs its optional parts: uv sync --extra meaning"
            ) from exc
        if missing_files(folder, spec):
            raise MeaningUnavailable("the meaning model is not downloaded: lib meaning setup")
        self.name, self.spec, self._np = spec.name, spec, np
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._eos = self._tokenizer.token_to_id("<|endoftext|>")
        options = ort.SessionOptions()
        options.log_severity_level = 3
        gpu_built = "CUDAExecutionProvider" in ort.get_available_providers()
        if device == "gpu" and not gpu_built:
            raise MeaningUnavailable("no GPU support installed: uv sync --extra gpu")
        providers = ["CPUExecutionProvider"]
        if device != "cpu" and gpu_built:
            if hasattr(ort, "preload_dlls"):
                ort.preload_dlls()  # the CUDA libraries that came with the gpu extra
            providers.insert(0, "CUDAExecutionProvider")
        self._session = ort.InferenceSession(str(folder / spec.onnx), options, providers=providers)
        self.device = "gpu" if "CUDAExecutionProvider" in self._session.get_providers() else "cpu"
        if device == "gpu" and self.device != "gpu":
            raise MeaningUnavailable("the GPU could not be used; check its driver (nvidia-smi)")
        self._past = [i.name for i in self._session.get_inputs() if i.name.startswith("past")]

    def _batch(self, texts: list[str]):
        """Vectors for several texts at once, padded on the left so each ends at the last
        position, where the model writes its summary of the text."""
        np = self._np
        ids = []
        for text in texts:
            tokens = self._tokenizer.encode(text, add_special_tokens=False).ids[: MAX_TOKENS - 1]
            ids.append([*tokens, self._eos])
        n = max(len(x) for x in ids)
        shape = (len(ids), n)
        feed = {
            "input_ids": np.zeros(shape, dtype=np.int64),
            "attention_mask": np.zeros(shape, dtype=np.int64),
            "position_ids": np.zeros(shape, dtype=np.int64),
        }
        for row, tokens in enumerate(ids):
            start = n - len(tokens)
            feed["input_ids"][row, start:] = tokens
            feed["attention_mask"][row, start:] = 1
            feed["position_ids"][row, start:] = np.arange(len(tokens))
        for name in self._past:  # an empty cache: the model sees the whole text at once
            feed[name] = np.zeros((len(ids), 8, 0, 128), dtype=np.float32)
        last = self._session.run(["last_hidden_state"], feed)[0][:, -1].astype(np.float32)
        return last / np.linalg.norm(last, axis=1, keepdims=True)

    def passages(self, texts: list[str]) -> list[bytes]:
        size = self.GPU_BATCH if self.device == "gpu" else 1
        out: list[bytes] = []
        for i in range(0, len(texts), size):
            out.extend(v.tobytes() for v in self._batch(texts[i : i + size]))
        return out

    def query(self, text: str) -> bytes:
        return self._batch([QUERY_PREFIX + text])[0].tobytes()

    def check(self) -> float:
        """Embed CHECK_TEXT and compare it with the reference machine's vector.

        Returns the cosine; raises MeaningUnavailable below CHECK_MIN, since this machine's
        vectors would not match the ones already stored under this model's name.
        """
        if not self.spec.check:
            return 1.0
        np = self._np
        reference = np.frombuffer(base64.b64decode(self.spec.check), dtype=np.int8)
        reference = reference.astype(np.float32) / np.linalg.norm(reference)
        mine = np.frombuffer(self.passages([CHECK_TEXT])[0], dtype=np.float32)
        cosine = float(reference @ mine)
        if cosine < CHECK_MIN:
            raise MeaningUnavailable(
                f"the meaning model gives different vectors on this {self.device} "
                f"(check {cosine:.4f}, needs {CHECK_MIN}); nothing was embedded. "
                "Try --device cpu, or report it"
            )
        return cosine


class Reranker:
    """Scores how well a page answers a question, from 0 to 1, by reading both together.

    Always on the CPU: it reads only the few pages near the cut-off, so a GPU would take
    longer to start than to finish.
    """

    BATCH = 8

    def __init__(self, folder: Path, spec: ModelSpec = RERANKER):
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise MeaningUnavailable(
                "meaning search needs its optional parts: uv sync --extra meaning"
            ) from exc
        if missing_files(folder, spec):
            raise MeaningUnavailable("the reranker is not downloaded: lib meaning setup")
        self.name, self._np = spec.name, np
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.enable_truncation(512)
        self._tokenizer.enable_padding()
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(folder / spec.onnx), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}

    def scores(self, question: str, pages: list[str]) -> list[float]:
        np = self._np
        out: list[float] = []
        for i in range(0, len(pages), self.BATCH):
            pairs = [
                (question, " ".join(p.split())[:RERANK_CHARS]) for p in pages[i : i + self.BATCH]
            ]
            encoded = self._tokenizer.encode_batch(pairs)
            feed = {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
            }
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = np.array([e.type_ids for e in encoded], dtype=np.int64)
            logits = self._session.run(None, feed)[0].reshape(len(pairs), -1)[:, 0]
            out.extend(float(x) for x in 1 / (1 + np.exp(-logits.astype(np.float64))))
        return out


def open_reranker(home: Path) -> "Reranker | None":
    """The reranker if it is downloaded, else None: search then works as it did before."""
    try:
        return Reranker(model_dir(home, RERANKER))
    except MeaningUnavailable:
        return None


# ---- the vector index -------------------------------------------------------------------


def to_int8(vector: bytes) -> bytes:
    """Store a float32 vector in a quarter of the space: each number as a whole number.

    Cosine similarity ignores a vector's length, so each vector gets its own scale (its
    largest number becomes 127) and no scale has to be stored. Measured on 6,772
    passages of real books and 304 questions: 99.2% of each top 10 stayed the same, and
    so did the first result for 99.3% of questions.
    """
    import numpy as np

    numbers = np.frombuffer(vector, dtype=np.float32)
    peak = float(np.abs(numbers).max()) if numbers.size else 0.0
    if peak == 0.0:
        return bytes(numbers.size)
    return np.round(numbers * (127.0 / peak)).astype(np.int8).tobytes()


def convert_old_vectors(conn: sqlite3.Connection) -> int:
    """Move vectors saved before migration 0011 (4-byte numbers) into the 1-byte table.

    Embedding again would take hours for a large library; converting takes seconds. Runs
    once: the old table is dropped afterwards. Returns how many vectors were converted.
    """
    old = conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'embedding_float32'"
    ).fetchone()
    if old is None:
        return 0
    empty = conn.execute("SELECT 1 FROM embedding_float32 LIMIT 1").fetchone() is None
    if not empty:
        try:
            import numpy  # noqa: F401  (to_int8 needs it; only the meaning extra has it)
        except ImportError:
            return 0  # kept until the meaning extra is installed
        conn.create_function("lifelong_to_int8", 1, to_int8, deterministic=True)
    own = not conn.in_transaction
    if own:
        conn.execute("BEGIN IMMEDIATE")
    try:
        moved = 0
        if not empty:
            moved = conn.execute(
                "INSERT OR IGNORE INTO embedding (model, text_sha256, vector)"
                " SELECT model, text_sha256, lifelong_to_int8(vector) FROM embedding_float32"
            ).rowcount
        conn.execute("DROP TABLE embedding_float32")
        if own:
            conn.execute("COMMIT")
    except Exception:
        if own:
            conn.execute("ROLLBACK")
        raise
    return moved


def load_vec(conn: sqlite3.Connection) -> None:
    """Load sqlite-vec into this connection (once)."""
    try:
        conn.execute("SELECT vec_version()")
        return
    except sqlite3.OperationalError:
        pass
    try:
        import sqlite_vec
    except ImportError as exc:
        raise MeaningUnavailable(
            "meaning search needs its optional parts: uv sync --extra meaning"
        ) from exc
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)


def pending(conn: sqlite3.Connection, model: str) -> list[tuple[str, str]]:
    """(text_sha256, text) for searchable passages with no vector from ``model`` yet."""
    convert_old_vectors(conn)
    return conn.execute(
        "SELECT p.text_sha256, min(p.text) FROM passage p"
        " WHERE p.text_sha256 IS NOT NULL AND NOT EXISTS (SELECT 1 FROM embedding e"
        " WHERE e.model = ? AND e.text_sha256 = p.text_sha256)"
        " GROUP BY p.text_sha256 ORDER BY min(p.id)",
        (model,),
    ).fetchall()


def coverage(conn: sqlite3.Connection, model: str) -> tuple[int, int]:
    """(passages with a vector, all passages) in the search index."""
    from . import search as searching

    searching.sync(conn)  # after an index change (migration 0011) the index starts empty
    convert_old_vectors(conn)
    done = conn.execute(
        "SELECT count(*) FROM passage_span p JOIN embedding e"
        " ON e.text_sha256 = p.text_sha256 AND e.model = ?",
        (model,),
    ).fetchone()[0]
    return done, conn.execute("SELECT count(*) FROM passage_span").fetchone()[0]


def index(conn: sqlite3.Connection, embedder, *, progress=None) -> int:
    """Embed every searchable passage that lacks a vector. Safe to stop and resume."""
    from . import search as searching

    searching.sync(conn)
    todo = pending(conn, embedder.name)
    for start in range(0, len(todo), BATCH_COMMIT):
        batch = todo[start : start + BATCH_COMMIT]
        vectors = embedder.passages([text for _, text in batch])
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.executemany(
                "INSERT OR IGNORE INTO embedding (model, text_sha256, vector) VALUES (?, ?, ?)",
                [
                    (embedder.name, sha, to_int8(vec))
                    for (sha, _), vec in zip(batch, vectors, strict=True)
                ],
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if progress:
            progress(min(start + BATCH_COMMIT, len(todo)), len(todo))
    return len(todo)


def forget_unused(conn: sqlite3.Connection) -> int:
    """Delete vectors whose text is no longer in the index (old editions, deleted works)."""
    convert_old_vectors(conn)
    cur = conn.execute(
        "DELETE FROM embedding WHERE NOT EXISTS"
        " (SELECT 1 FROM passage_span p WHERE p.text_sha256 = embedding.text_sha256)"
    )
    return cur.rowcount


def nearest(
    conn: sqlite3.Connection, query_vector: bytes, model: str, k: int
) -> list[tuple[int, float]]:
    """The ``k`` passages closest in meaning: (passage id, cosine similarity), best first."""
    load_vec(conn)
    convert_old_vectors(conn)
    rows = conn.execute(
        "SELECT p.id, 1 - vec_distance_cosine(vec_int8(e.vector), vec_int8(?)) AS similarity"
        " FROM passage_span p JOIN embedding e ON e.text_sha256 = p.text_sha256 AND e.model = ?"
        " ORDER BY similarity DESC LIMIT ?",
        (to_int8(query_vector), model, k),
    ).fetchall()
    return [(r[0], r[1]) for r in rows]
