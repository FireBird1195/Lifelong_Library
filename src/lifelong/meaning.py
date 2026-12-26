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
)
DEFAULT_MODEL = QWEN3_FULL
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


class Embedder:
    """Turns text into unit-length vectors with an ONNX embedding model."""

    def __init__(self, folder: Path, spec: ModelSpec = DEFAULT_MODEL):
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
        self.name, self._np = spec.name, np
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._eos = self._tokenizer.token_to_id("<|endoftext|>")
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(folder / spec.onnx), options, providers=["CPUExecutionProvider"]
        )
        self._past = [i.name for i in self._session.get_inputs() if i.name.startswith("past")]

    def _one(self, text: str):
        np = self._np
        ids = self._tokenizer.encode(text, add_special_tokens=False).ids[: MAX_TOKENS - 1]
        ids.append(self._eos)  # the model reads its summary of the text from the last token
        n = len(ids)
        feed = {
            "input_ids": np.array([ids], dtype=np.int64),
            "attention_mask": np.ones((1, n), dtype=np.int64),
            "position_ids": np.arange(n, dtype=np.int64)[None],
        }
        for name in self._past:  # an empty cache: the model sees the whole text at once
            feed[name] = np.zeros((1, 8, 0, 128), dtype=np.float32)
        last = self._session.run(["last_hidden_state"], feed)[0][0, -1].astype(np.float32)
        return last / np.linalg.norm(last)

    def passages(self, texts: list[str]) -> list[bytes]:
        return [self._one(t).tobytes() for t in texts]

    def query(self, text: str) -> bytes:
        return self._one(QUERY_PREFIX + text).tobytes()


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
