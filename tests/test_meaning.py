"""Meaning search: vectors stored once per text, fused with keywords, exact words first.

These tests use a small stand-in model so they run in a second and need no download. It
gives each word a direction, with a few words sharing one so that "cash" and "money"
mean the same thing to it. That is enough to test the plumbing; the real model is tried
at the end, only when its files are present.
"""

import hashlib
import os
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from lifelong import archive, evaluate, meaning
from lifelong import search as searching
from lifelong.archive import Library
from lifelong.cli import app
from lifelong.parsers import ParsedBlock, ParseResult

pytest.importorskip("sqlite_vec")

SAME_MEANING = {"cash": "money", "wealth": "money", "rich": "money", "dosh": "money"}


class FakeEmbedder:
    """One direction per word; synonyms share a direction. Unit vectors, float32."""

    def __init__(self, name: str = "fake-words@1"):
        self.name = name
        self.queries: list[str] = []
        self.embedded: list[str] = []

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


def _text_parser(path: Path) -> ParseResult:
    pages = path.read_text(encoding="utf-8").split("\f")
    blocks = [
        ParsedBlock(seq=i + 1, kind="page", text=t, file_page=i + 1) for i, t in enumerate(pages)
    ]
    return ParseResult("test-text", "1", {}, blocks, title=path.stem, report={"pages": len(pages)})


@pytest.fixture
def add_pages(monkeypatch, tmp_path):
    """add_pages(lib, name, *pages) adds a work whose pages are the given texts."""
    monkeypatch.setitem(archive.PARSERS, ".txt", ("text/plain", _text_parser))

    def add(lib: Library, name: str, *pages: str):
        source = tmp_path / f"{name}.txt"
        source.write_text("\f".join(pages), encoding="utf-8")
        return lib.add_file(source)

    return add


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
    monkeypatch.setattr(meaning, "Embedder", lambda folder, spec=None: fake)
    runner = CliRunner()
    runner.invoke(app, ["init"])
    with Library(tmp_path / "home") as lib:
        add_pages(lib, "advice", MONEY, GARDEN, SLEEP)

    indexed = runner.invoke(app, ["meaning", "index"])
    assert indexed.exit_code == 0, indexed.output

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
