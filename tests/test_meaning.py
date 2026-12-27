"""Meaning search: vectors stored once per text, fused with keywords, exact words first.

These tests use a small stand-in model so they run in a second and need no download. It
gives each word a direction, with a few words sharing one so that "cash" and "money"
mean the same thing to it. That is enough to test the plumbing; the real model is tried
at the end, only when its files are present.
"""

import base64
import hashlib
import io
import os
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from lifelong import evaluate, meaning
from lifelong import search as searching
from lifelong.archive import Library
from lifelong.cli import app

pytest.importorskip("sqlite_vec")

SAME_MEANING = {"cash": "money", "wealth": "money", "rich": "money", "dosh": "money"}


class FakeEmbedder:
    """One direction per word; synonyms share a direction. Unit vectors, float32."""

    device = "cpu"

    def __init__(self, name: str = "fake-words@1"):
        self.name = name
        self.queries: list[str] = []
        self.embedded: list[str] = []
        self.checked = 0

    def check(self) -> float:
        self.checked += 1
        return 1.0

    def _vector(self, text: str) -> bytes:
        v = np.zeros(meaning.DIMS, dtype=np.float32)
        for word in text.lower().replace(".", " ").replace(",", " ").replace(":", " ").split():
            word = SAME_MEANING.get(word, word)
            v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % meaning.DIMS] += 1.0
        norm = np.linalg.norm(v)
        return (v / norm if norm else v).tobytes()

    def passages(self, texts: list[str]) -> list[bytes]:
        self.embedded.extend(texts)
        return [self._vector(t) for t in texts]

    def query(self, text: str) -> bytes:
        self.queries.append(text)
        return self._vector(text)


# Short pages, so that one shared meaning is a large part of each (the stand-in is crude).
MONEY = "Invest your money."
GARDEN = "Water tomatoes deeply."
SLEEP = "Wake at a fixed time."


def ready(lib, add_pages, embedder=None):
    add_pages(lib, "advice", MONEY, GARDEN, SLEEP)
    embedder = embedder or FakeEmbedder()
    meaning.load_vec(lib.conn)
    meaning.index(lib.conn, embedder)
    return embedder


# ---- storing vectors ----------------------------------------------------------------------


def test_every_passage_gets_one_vector_and_indexing_again_does_nothing(lib, add_pages):
    embedder = ready(lib, add_pages)
    done, total = meaning.coverage(lib.conn, embedder.name)
    assert done == total == 3
    assert meaning.index(lib.conn, embedder) == 0  # nothing new to embed


def test_the_same_text_in_two_editions_is_embedded_once(lib, add_pages):
    embedder = ready(lib, add_pages)
    before = len(embedder.embedded)
    # A reprint: a different file, with the same three pages and one new one.
    add_pages(lib, "advice-reprint", MONEY, GARDEN, SLEEP, "A new preface.")
    assert meaning.index(lib.conn, embedder) == 1  # only the new page
    assert embedder.embedded[before:] == ["A new preface."]
    done, total = meaning.coverage(lib.conn, embedder.name)
    assert done == total == 7  # both copies are searchable by meaning


def test_vectors_from_different_models_are_never_mixed(lib, add_pages):
    ready(lib, add_pages)
    other = FakeEmbedder("another-model@2")
    assert meaning.coverage(lib.conn, other.name) == (0, 3)
    assert len(meaning.pending(lib.conn, other.name)) == 3
    assert searching.search(lib.conn, "money", embedder=other)[0].similarity is None


def test_vectors_for_deleted_works_can_be_forgotten(lib, add_pages):
    ready(lib, add_pages)
    receipt = add_pages(lib, "temporary", "Completely different words about kites.")
    meaning.index(lib.conn, FakeEmbedder())
    lib.delete_work(receipt.work_id, "test")
    searching.sync(lib.conn)
    assert meaning.forget_unused(lib.conn) == 1
    assert meaning.coverage(lib.conn, "fake-words@1") == (3, 3)


# ---- searching ----------------------------------------------------------------------------


def test_a_page_with_none_of_your_words_is_found_by_meaning(lib, add_pages):
    embedder = ready(lib, add_pages)
    hits = searching.search(lib.conn, "cash", embedder=embedder)
    assert [h.snippet for h in hits if h.meaning_only]
    top = hits[0]
    assert top.meaning_only and "money" in top.snippet
    assert top.similarity >= searching.MIN_SIMILARITY
    assert top.quote is None  # nothing of yours to pin: you choose the words to cite


def test_without_an_embedder_search_is_keywords_only(lib, add_pages):
    ready(lib, add_pages)
    assert searching.search(lib.conn, "cash") == []


def test_exact_words_always_come_before_meaning_matches(lib, add_pages):
    add_pages(lib, "mixed", "money money money", "A tip about cash: count it twice.")
    embedder = FakeEmbedder()
    meaning.load_vec(lib.conn)
    meaning.index(lib.conn, embedder)
    hits = searching.search(lib.conn, "cash", embedder=embedder)
    assert hits[0].exact and "count it twice" in hits[0].snippet
    assert hits[1].meaning_only  # closer in meaning, but none of your words


def test_weak_matches_by_meaning_alone_are_left_out(lib, add_pages):
    embedder = ready(lib, add_pages)
    # One shared word in a long unrelated question: similar, but under the threshold.
    query = "which tomatoes grow best in pots on a north facing balcony in winter"
    hits = searching.search(lib.conn, query, embedder=embedder)
    assert all(not h.meaning_only for h in hits)


def test_exact_only_searches_never_ask_the_model(lib, add_pages):
    embedder = ready(lib, add_pages)
    searching.search(lib.conn, "money", embedder=embedder, exact_only=True)
    assert embedder.queries == []


def test_a_benchmark_run_records_which_model_it_used(lib, add_pages):
    embedder = ready(lib, add_pages)
    config = evaluate.config(lib.conn, embedder)
    assert config["meaning_model"] == embedder.name
    assert config["min_similarity"] == searching.MIN_SIMILARITY
    assert config["search"].endswith("+meaning-rrf")
    assert "meaning_model" not in evaluate.config(lib.conn)


# ---- the command line ---------------------------------------------------------------------


def test_cli_uses_meaning_when_indexed_and_not_when_told_not_to(tmp_path, monkeypatch, add_pages):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    fake = FakeEmbedder(meaning.DEFAULT_MODEL.name)
    monkeypatch.setattr(meaning, "Embedder", lambda folder, spec=None, device="auto": fake)
    runner = CliRunner()
    runner.invoke(app, ["init"])
    with Library(tmp_path / "home") as lib:
        add_pages(lib, "advice", MONEY, GARDEN, SLEEP)

    indexed = runner.invoke(app, ["meaning", "index"])
    assert indexed.exit_code == 0, indexed.output
    assert fake.checked == 1  # the reference vector is checked before anything is written

    found = runner.invoke(app, ["search", "cash"])
    assert found.exit_code == 0, found.output
    assert "similar meaning" in found.output and "none of your words" in found.output

    plain = runner.invoke(app, ["search", "cash", "--no-meaning"])
    assert "similar meaning" not in plain.output


def test_cli_status_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    runner.invoke(app, ["init"])
    status = runner.invoke(app, ["meaning", "status"])
    assert "not downloaded" in status.output and "lib meaning setup" in status.output


def test_asking_for_meaning_without_the_model_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    runner.invoke(app, ["init"])
    result = runner.invoke(app, ["search", "cash", "--meaning"])
    assert result.exit_code != 0
    assert "lib meaning setup" in result.output


# ---- the real model, when it is on this machine ---------------------------------------------

REAL = os.environ.get("LIFELONG_MEANING_MODEL")


@pytest.mark.skipif(not REAL, reason="set LIFELONG_MEANING_MODEL to the model folder to run")
def test_the_real_model_finds_a_paraphrase(lib, add_pages):
    embedder = meaning.Embedder(Path(REAL))
    assert embedder.check() > 0.9999  # this machine reproduces the reference vector
    add_pages(
        lib,
        "real",
        "Keep spending below what you earn and invest the money you save each month.",
        "Water tomatoes deeply twice a week and mulch the beds to keep the soil cool.",
    )
    meaning.load_vec(lib.conn)
    meaning.index(lib.conn, embedder)
    hits = searching.search(lib.conn, "how do I build up savings", embedder=embedder)
    assert len(hits) == 1 and hits[0].meaning_only and "invest the money" in hits[0].snippet


# ---- storing vectors small (migration 0011) ------------------------------------------------


def test_one_byte_numbers_keep_the_order_of_similar_vectors():
    rng = np.random.default_rng(3)
    vectors = rng.standard_normal((200, meaning.DIMS)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    question = vectors[0] + 0.5 * rng.standard_normal(meaning.DIMS).astype(np.float32)
    small = np.stack(
        [np.frombuffer(meaning.to_int8(v.tobytes()), dtype=np.int8) for v in vectors]
    ).astype(np.float32)
    assert len(meaning.to_int8(vectors[0].tobytes())) == meaning.DIMS  # a quarter of 4 bytes
    exact = np.argsort(-(vectors @ question))[:10]
    small /= np.linalg.norm(small, axis=1, keepdims=True)
    rough = np.argsort(-(small @ question))[:10]
    assert exact[0] == rough[0] and len(set(exact) & set(rough)) >= 9
    assert meaning.to_int8(bytes(16)) == bytes(4)  # an all-zero vector stays zero


def test_vectors_saved_before_the_change_are_converted_not_embedded_again(lib, add_pages):
    embedder = ready(lib, add_pages)
    before = len(embedder.embedded)
    # Put the library back as it was before migration 0011: 4-byte numbers, old table.
    lib.conn.execute(
        "CREATE TABLE embedding_float32 (model TEXT NOT NULL, text_sha256 TEXT NOT NULL,"
        " vector BLOB NOT NULL, PRIMARY KEY (model, text_sha256)) STRICT, WITHOUT ROWID"
    )
    texts = dict(lib.conn.execute("SELECT text_sha256, text FROM passage"))
    lib.conn.executemany(
        "INSERT INTO embedding_float32 VALUES (?, ?, ?)",
        [(embedder.name, sha, embedder._vector(text)) for sha, text in texts.items()],
    )
    lib.conn.execute("DELETE FROM embedding")
    assert meaning.coverage(lib.conn, embedder.name) == (3, 3)  # converted on first use
    assert meaning.index(lib.conn, embedder) == 0
    assert len(embedder.embedded) == before  # nothing was embedded again
    old = "SELECT count(*) FROM sqlite_schema WHERE name = 'embedding_float32'"
    assert lib.conn.execute(old).fetchone()[0] == 0
    assert "money" in searching.search(lib.conn, "cash", embedder=embedder)[0].snippet


# ---- downloading the model -----------------------------------------------------------------

BODY = b"weights " * 1000


def _spec(**changes):
    values = {
        "name": "tiny-model@1",
        "repo": "example/tiny",
        "revision": "abc",
        "files": {"onnx/model.onnx_data": hashlib.sha256(BODY).hexdigest()},
        "onnx": "onnx/model.onnx",
        "download_bytes": len(BODY),
    }
    values.update(changes)
    return meaning.ModelSpec(**values)


class _Response(io.BytesIO):
    def __init__(self, data, status):
        super().__init__(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _serve(monkeypatch, asked):
    def urlopen(request, timeout):
        wanted = request.get_header("Range")
        asked.append(wanted)
        start = int(wanted.split("=")[1].rstrip("-")) if wanted else 0
        return _Response(BODY[start:], 206 if wanted else 200)

    monkeypatch.setattr(meaning.urllib.request, "urlopen", urlopen)


def test_an_interrupted_download_carries_on_where_it_stopped(tmp_path, monkeypatch):
    spec = _spec()
    folder = meaning.model_dir(tmp_path, spec)
    (folder / "onnx").mkdir(parents=True)
    (folder / "onnx" / "model.onnx_data.partial").write_bytes(BODY[:3000])
    asked = []
    _serve(monkeypatch, asked)

    meaning.download(tmp_path, spec, progress=lambda _: None)

    assert asked == ["bytes=3000-"]
    assert (folder / "onnx" / "model.onnx_data").read_bytes() == BODY
    assert not (folder / "onnx" / "model.onnx_data.partial").exists()


def test_a_download_that_does_not_match_its_checksum_is_thrown_away(tmp_path, monkeypatch):
    spec = _spec(files={"onnx/model.onnx_data": "0" * 64})
    _serve(monkeypatch, [])
    with pytest.raises(meaning.MeaningUnavailable, match="checksum"):
        meaning.download(tmp_path, spec, progress=lambda _: None)
    assert not list(meaning.model_dir(tmp_path, spec).rglob("model.onnx_data*"))


def test_the_download_is_refused_without_room_for_it(tmp_path, monkeypatch):
    asked = []
    _serve(monkeypatch, asked)
    huge = _spec(download_bytes=10**15)
    with pytest.raises(meaning.MeaningUnavailable, match="GB free"):
        meaning.download(tmp_path, huge, progress=lambda _: None)
    assert asked == []


def test_files_already_downloaded_are_not_fetched_again(tmp_path, monkeypatch):
    spec = _spec(download_bytes=10**15)  # would be refused if anything were left to fetch
    target = meaning.model_dir(tmp_path, spec) / "onnx" / "model.onnx_data"
    target.parent.mkdir(parents=True)
    target.write_bytes(BODY)
    asked = []
    _serve(monkeypatch, asked)
    meaning.download(tmp_path, spec, progress=lambda _: None)
    assert asked == []


def test_the_default_model_is_full_precision():
    spec = meaning.DEFAULT_MODEL
    assert spec.onnx in spec.files and "int8" not in spec.name
    assert spec.name != meaning.QWEN3_INT8.name  # so old vectors are never mixed with new


# ---- the same vectors on every computer -----------------------------------------------------


class _Session:
    """Stands in for an ONNX Runtime session: returns a chosen vector as the last state."""

    def __init__(self, vector):
        self.vector = vector

    def run(self, outputs, feed):
        rows, length = feed["input_ids"].shape
        out = np.zeros((rows, length, meaning.DIMS), dtype=np.float32)
        out[:, -1] = self.vector
        return [out]


def _embedder_returning(vector):
    embedder = object.__new__(meaning.Embedder)
    embedder.spec, embedder._np, embedder.device = meaning.QWEN3_FULL, np, "cpu"
    embedder._past = []
    embedder._eos = 0
    embedder._tokenizer = type(
        "T", (), {"encode": lambda self, t, add_special_tokens: type("E", (), {"ids": [1, 2, 3]})()}
    )()
    embedder._session = _Session(vector)
    return embedder


def _reference():
    raw = np.frombuffer(base64.b64decode(meaning.QWEN3_FULL.check), dtype=np.int8)
    return raw.astype(np.float32) / np.linalg.norm(raw)


def test_a_machine_that_reproduces_the_reference_vector_passes_the_check():
    assert _embedder_returning(_reference()).check() > 0.9999


def test_a_machine_whose_vectors_differ_is_stopped_before_it_embeds_anything():
    rng = np.random.default_rng(1)
    off = _reference() + rng.normal(0, 0.02, meaning.DIMS).astype(np.float32)  # cosine about 0.85
    with pytest.raises(meaning.MeaningUnavailable, match="different vectors"):
        _embedder_returning(off).check()


def test_the_8bit_model_has_no_reference_because_it_differs_by_processor():
    assert meaning.QWEN3_INT8.check == "" and meaning.QWEN3_FULL.check


def test_padding_several_texts_together_gives_each_its_own_last_token(monkeypatch):
    embedder = _embedder_returning(_reference())
    lengths = {"short": [5], "a much longer text": [5, 6, 7, 8]}
    embedder._tokenizer = type(
        "T",
        (),
        {"encode": lambda self, t, add_special_tokens: type("E", (), {"ids": lengths[t]})()},
    )()
    seen = {}

    def run(outputs, feed):
        seen.update(feed)
        return _Session(_reference()).run(outputs, feed)

    embedder._session.run = run
    embedder._batch(["short", "a much longer text"])
    assert seen["input_ids"].tolist() == [[0, 0, 0, 5, 0], [5, 6, 7, 8, 0]]
    assert seen["attention_mask"].tolist() == [[0, 0, 0, 1, 1], [1, 1, 1, 1, 1]]
    assert seen["position_ids"].tolist() == [[0, 0, 0, 0, 1], [0, 1, 2, 3, 4]]


# ---- rescuing pages just under the cut-off (decision 0022) -----------------------------------


class FakeReranker:
    """Vouches for a page when it contains one of ``vouch_for``; records what it read."""

    name = "fake-reranker@1"

    def __init__(self, *vouch_for: str):
        self.vouch_for = vouch_for
        self.read: list[str] = []

    def scores(self, question: str, pages: list[str]) -> list[float]:
        self.read.extend(pages)
        return [0.9 if any(w in p for w in self.vouch_for) else 0.001 for p in pages]


# "cash in jars" shares one meaning ("cash" is "money") with MONEY and no word with any
# page: close (1/3), but under the 0.50 cut-off and over the 0.30 rescue floor.
CLOSE = "cash in jars"


def test_a_close_page_the_reranker_vouches_for_is_rescued(lib, add_pages):
    embedder = ready(lib, add_pages)
    embedder.reranker = FakeReranker("money")
    hits = searching.search(lib.conn, CLOSE, embedder=embedder)
    assert len(hits) == 1 and "money" in hits[0].snippet
    top = hits[0]
    assert top.meaning_only and not top.weak and top.rerank == 0.9
    assert searching.RESCUE_FLOOR <= top.similarity < searching.MIN_SIMILARITY


def test_a_close_page_the_reranker_rejects_stays_out_but_can_be_asked_for(lib, add_pages):
    embedder = ready(lib, add_pages)
    embedder.reranker = FakeReranker("nothing like this")
    assert searching.search(lib.conn, CLOSE, embedder=embedder) == []
    closest = searching.search(lib.conn, CLOSE, embedder=embedder, include_weak=True)
    assert closest and all(h.weak for h in closest)
    assert "money" in closest[0].snippet  # closest first


def test_without_a_reranker_nothing_under_the_cut_off_counts(lib, add_pages):
    embedder = ready(lib, add_pages)
    assert searching.search(lib.conn, CLOSE, embedder=embedder) == []
    weak = searching.search(lib.conn, CLOSE, embedder=embedder, include_weak=True)
    assert weak and all(h.weak and h.rerank is None for h in weak)


def test_the_reranker_reads_only_pages_under_the_cut_off(lib, add_pages):
    embedder = ready(lib, add_pages)
    embedder.reranker = FakeReranker("money")
    hits = searching.search(lib.conn, "cash", embedder=embedder)  # MONEY is close: 1.0
    assert hits[0].meaning_only and hits[0].rerank is None
    assert not any("money" in page for page in embedder.reranker.read)


def test_weak_matches_come_after_every_real_result(lib, add_pages):
    add_pages(lib, "jars", "Cash in jars is safe from banks.")
    embedder = ready(lib, add_pages)
    hits = searching.search(lib.conn, CLOSE, embedder=embedder, include_weak=True)
    real = [h.weak for h in hits]
    assert real[0] is False and True in real  # your exact words first, then the weak ones
    assert real == sorted(real)
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))


def test_answers_never_use_weak_matches(lib, add_pages):
    from lifelong import answers, models

    embedder = ready(lib, add_pages)
    embedder.reranker = FakeReranker("nothing like this")
    choice = models.Choice("ollama", "never-called")
    answer = answers.ask(lib.conn, CLOSE, choice, embedder=embedder, record=False)
    assert answer.abstained and not answer.quotes


def test_a_benchmark_run_records_the_reranker_and_its_settings(lib, add_pages):
    embedder = ready(lib, add_pages)
    embedder.reranker = FakeReranker()
    config = evaluate.config(lib.conn, embedder)
    assert config["reranker"] == "fake-reranker@1"
    assert config["rescue_min"] == searching.RESCUE_MIN
    assert config["search"].endswith("+meaning-rrf+rescue")


def test_cli_says_why_nothing_counted_and_shows_the_closest(tmp_path, monkeypatch, add_pages):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    fake = FakeEmbedder(meaning.DEFAULT_MODEL.name)
    monkeypatch.setattr(meaning, "Embedder", lambda folder, spec=None, device="auto": fake)
    runner = CliRunner()
    runner.invoke(app, ["init"])
    with Library(tmp_path / "home") as lib:
        add_pages(lib, "advice", MONEY, GARDEN, SLEEP)
    assert runner.invoke(app, ["meaning", "index"]).exit_code == 0

    monkeypatch.setattr(meaning, "open_reranker", lambda home: None)
    nothing = runner.invoke(app, ["search", CLOSE])
    assert "No page is close enough to your question to count" in nothing.output
    assert "file page 1" in nothing.output and "closeness 0.33" in nothing.output

    monkeypatch.setattr(meaning, "open_reranker", lambda home: FakeReranker("money"))
    rescued = runner.invoke(app, ["search", CLOSE])
    assert "kept by the reranker (0.90)" in rescued.output


def test_the_reranker_is_pinned_and_small():
    spec = meaning.RERANKER
    assert len(spec.revision) == 40 and spec.revision.startswith(spec.name.split("@")[1])
    assert all(len(sha) == 64 for sha in spec.files.values())
    assert spec.onnx in spec.files and spec.download_bytes < 100_000_000


REAL_RERANKER = os.environ.get("LIFELONG_RERANKER_MODEL")


@pytest.mark.skipif(not REAL_RERANKER, reason="set LIFELONG_RERANKER_MODEL to its folder to run")
def test_the_real_reranker_tells_an_answer_from_a_stranger():
    reranker = meaning.Reranker(Path(REAL_RERANKER))
    answer, stranger = reranker.scores(
        "should I work long hours to get ahead?",
        [
            "Multitasking. Answer messages while you read and listen to lectures while you"
            " work. Doing two things at once is how busy people get ahead.",
            "Plant tomatoes deep, burying the stem up to the first leaves.",
        ],
    )
    assert answer >= searching.RESCUE_MIN > stranger
