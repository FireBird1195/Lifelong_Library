"""The benchmark: questions with known answers, scored the same way every time."""

import json
import random
import sqlite3
from collections import Counter
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from lifelong import anchors
from lifelong import evaluate as evals
from lifelong.cli import app

FIXTURES = Path(__file__).parent / "fixtures"
TASKS = FIXTURES / "eval-tasks.jsonl"
QUOTE = "Use ROW_NUMBER() to assign one position to each row."


@pytest.fixture
def corpus(lib):
    for pdf in sorted((FIXTURES / "corpus").glob("*.pdf")):
        lib.add_file(pdf)
    return lib


def write_tasks(tmp_path, *rows) -> Path:
    path = tmp_path / "tasks.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


# ---- the public question set ------------------------------------------------------------


def test_public_tasks_are_well_formed():
    tasks = evals.load_tasks(TASKS)
    assert len(tasks) == len({t.id for t in tasks}) >= 50
    assert set(Counter(t.kind for t in tasks)) == set(evals.KINDS)
    for t in tasks:  # splits in the file are the ones the hash gives, so nobody hand-picked
        assert t.split == evals.split_for(t.query)


def test_keyword_search_baseline(corpus):
    """The floors keyword search must keep. Questions and paraphrases are measured, not floored:
    they are what later phases have to improve."""
    run = evals.run(corpus.conn, evals.load_tasks(TASKS), source=TASKS.name, split="all")
    kinds = run.metrics["by_kind"]
    assert kinds["exact"]["hit@1"] == 1.0  # the spelling is the meaning
    assert kinds["words"]["hit@1"] >= 0.9
    assert run.metrics["abstain"]["rate"] == 1.0  # never invent an answer
    assert run.metrics["skipped"] == 0
    assert run.metrics["latency_ms"]["p95"] is not None
    # Both sides of a disagreement: keywords manage it only when both books use your words
    # (most conflict questions are natural questions; meaning search lifts this).
    assert kinds["conflict"]["hit@5"] >= 0.3
    assert {"question", "meaning"} <= set(kinds)
    assert run.config["chunker"] and run.config["works"] == 7


def test_runs_are_saved_and_permanent(corpus):
    run = evals.run(corpus.conn, evals.load_tasks(TASKS), source=TASKS.name, split="dev")
    saved = evals.get_run(corpus.conn, run.id)
    assert saved.metrics == run.metrics
    assert all(r["split"] == "dev" for r in saved.results)
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        corpus.conn.execute("UPDATE eval_run SET source = 'x'")
    with pytest.raises(sqlite3.DatabaseError, match="permanent"):
        corpus.conn.execute("DELETE FROM eval_run")


# ---- task files ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row, message",
    [
        ({"id": "a", "query": "x", "kind": "vibes", "expect": []}, "kind must be"),
        (
            {
                "id": "a",
                "query": "x",
                "kind": "abstain",
                "expect": [{"title": "T", "file_page": 1}],
            },
            "no expected answers",
        ),
        ({"id": "a", "query": "x", "kind": "words", "expect": []}, "at least one"),
        ({"id": "a", "query": "x", "expect": [{"file_page": 1}]}, "title or a work_id"),
        ({"id": "a", "query": "x", "expect": [{"title": "T"}]}, "file_page or contains"),
        ({"id": "a", "query": "x", "expect": [{"title": "T", "file_page": 0}]}, "whole number"),
        ({"id": "a", "query": " ", "expect": []}, "missing query"),
        (
            {
                "id": "a",
                "query": "x",
                "kind": "conflict",
                "expect": [{"title": "T", "file_page": 1}, {"title": "T", "file_page": 2}],
            },
            "two different works",
        ),
        ({"id": "a", "query": "x", "colour": "red"}, "unknown field"),
    ],
)
def test_bad_task_files_are_refused_with_the_line(tmp_path, row, message):
    with pytest.raises(evals.EvalError, match=message) as err:
        evals.load_tasks(write_tasks(tmp_path, row))
    assert "line 1" in str(err.value)


def test_duplicate_ids_and_bad_json_are_refused(tmp_path):
    row = {"id": "a", "query": "x", "expect": [{"title": "T", "file_page": 1}]}
    with pytest.raises(evals.EvalError, match="used twice"):
        evals.load_tasks(write_tasks(tmp_path, row, row))
    path = tmp_path / "broken.jsonl"
    path.write_text('{"id": "a",\n', encoding="utf-8")
    with pytest.raises(evals.EvalError, match="not valid JSON"):
        evals.load_tasks(path)


def test_split_is_stable_and_sets_aside_about_one_in_five():
    queries = [f"question number {i}" for i in range(2000)]
    holdout = sum(evals.split_for(q) == "holdout" for q in queries)
    assert 300 < holdout < 500
    assert evals.split_for("Base  Rates") == evals.split_for("base rates")  # spacing, case


def test_fingerprint_ignores_order():
    tasks = evals.load_tasks(TASKS)
    assert evals.tasks_sha256(tasks) == evals.tasks_sha256(list(reversed(tasks)))
    assert evals.tasks_sha256(tasks) != evals.tasks_sha256(tasks[1:])


# ---- your own questions ------------------------------------------------------------------


@pytest.fixture
def window_book(lib, edition_a):
    receipt = lib.add_file(edition_a, title="Window functions", label="A")
    anchor = anchors.pin(lib.conn, receipt.edition_id, 2, QUOTE)
    return receipt, anchor


def test_a_question_survives_a_new_edition(lib, window_book, edition_b):
    """The answer is 'the page that says this', not 'page 2 of edition A'."""
    receipt, anchor = window_book
    task = evals.add_task(lib.conn, "ROW_NUMBER()", anchor_ids=[anchor], kind="exact")
    assert task.expect[0].contains == QUOTE and task.expect[0].file_page is None
    first = evals.run(lib.conn, evals.library_tasks(lib.conn), split="all")
    assert first.results[0]["rank"] == 1 and first.results[0]["top"][0].endswith("p.2")

    lib.add_file(edition_b, work_id=receipt.work_id, label="B")  # the lesson moves to page 3
    second = evals.run(lib.conn, evals.library_tasks(lib.conn), split="all")
    assert second.results[0]["rank"] == 1 and second.results[0]["top"][0].endswith("p.3")


def test_questions_need_a_working_citation(lib, window_book):
    _, anchor = window_book
    with pytest.raises(evals.EvalError, match="--anchor"):
        evals.add_task(lib.conn, "ranking rows")
    with pytest.raises(evals.EvalError, match="takes no --anchor"):
        evals.add_task(lib.conn, "photosynthesis", anchor_ids=[anchor], kind="abstain")
    with pytest.raises(evals.EvalError, match="unavailable"):
        evals.add_task(lib.conn, "ranking rows", anchor_ids=["anc_missing"])
    evals.add_task(lib.conn, "ranking rows", anchor_ids=[anchor])
    with pytest.raises(evals.EvalError, match="already asked"):
        evals.add_task(lib.conn, "ranking rows", anchor_ids=[anchor])


def test_questions_are_retired_never_edited(lib, window_book):
    _, anchor = window_book
    task = evals.add_task(lib.conn, "ranking rows", anchor_ids=[anchor])
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        lib.conn.execute("UPDATE eval_task SET query = 'other' WHERE id = ?", (task.id,))
    with pytest.raises(sqlite3.DatabaseError, match="permanent"):
        lib.conn.execute("DELETE FROM eval_task WHERE id = ?", (task.id,))
    evals.retire_task(lib.conn, task.id)
    assert evals.library_tasks(lib.conn) == []
    assert len(evals.library_tasks(lib.conn, include_retired=True)) == 1
    with pytest.raises(evals.EvalError, match="no open question"):
        evals.retire_task(lib.conn, task.id)
    evals.add_task(lib.conn, "ranking rows", anchor_ids=[anchor])  # the corrected version


def test_questions_about_deleted_books_are_skipped(lib, window_book):
    receipt, anchor = window_book
    evals.add_task(lib.conn, "ROW_NUMBER()", anchor_ids=[anchor], kind="exact")
    evals.add_task(lib.conn, "photosynthesis", kind="abstain")
    lib.delete_work(receipt.work_id)
    run = evals.run(lib.conn, evals.library_tasks(lib.conn), split="all")
    assert run.metrics["skipped"] == 1
    assert run.metrics["overall"] == {"tasks": 0}
    assert run.metrics["abstain"] == {"tasks": 1, "rate": 1.0}


def test_a_disagreement_counts_only_when_both_sides_are_found(corpus):
    """Phase 4 must show both sides of a disagreement; search has to find both first."""

    def pin(title, page, quote):
        edition = corpus.conn.execute(
            "SELECT e.id FROM edition e JOIN work w ON w.id = e.work_id WHERE w.title = ?",
            (title,),
        ).fetchone()[0]
        return anchors.pin(corpus.conn, edition, page, quote)

    own = pin("Deciding Well", 8, "Wealth comes from time and patience")
    work = pin("Income First", 1, "More clients and more hours mean more income")
    with pytest.raises(evals.EvalError, match="two different works"):
        evals.add_task(corpus.conn, "longer hours", anchor_ids=[own], kind="conflict")
    evals.add_task(corpus.conn, "longer hours", anchor_ids=[own, work], kind="conflict")
    evals.add_task(corpus.conn, "patience", anchor_ids=[own, work], kind="conflict")
    run = evals.run(corpus.conn, evals.library_tasks(corpus.conn), split="all")
    both, one = run.results
    assert both["sides"] == [2, 2] and both["rank"] == 1  # the two sides fill the top places
    assert one["sides"] == [1, 2] and one["rank"] is None  # one side alone is a miss


# ---- scoring and comparing ---------------------------------------------------------------


def result(task_id, rank, kind="words", hits=10, ms=1.0):
    return {"id": task_id, "kind": kind, "status": "scored", "rank": rank, "hits": hits, "ms": ms}


def test_metrics_by_hand():
    results = [result("a", 1), result("b", 2), result("c", 7), result("d", None)]
    m = evals.score(results)["overall"]
    assert (m["hit@1"], m["hit@5"], m["hit@10"]) == (0.25, 0.5, 0.75)
    assert m["mrr"] == round((1 + 1 / 2 + 1 / 7) / 4, 4)


def test_latency_percentiles_are_nearest_rank():
    results = [result(str(i), 1, ms=float(i)) for i in range(1, 21)]
    assert evals.score(results)["latency_ms"] == {"p50": 10.0, "p95": 19.0}


def fake_run(results, **changes):
    run = evals.Run(
        id="run_x",
        started_at="2026-12-20T00:00:00Z",
        source="t",
        tasks_sha256="same",
        split="dev",
        config={"chunker": "lines-v1"},
        metrics=evals.score(results),
        results=results,
    )
    for key, value in changes.items():
        setattr(run, key, value)
    return run


def test_compare_names_what_changed():
    before = fake_run(
        [result("a", None), result("b", 1), result("c", 3), result("z", None, "abstain", 0)]
    )
    after = fake_run(
        [result("a", 2), result("b", None), result("c", 1), result("z", None, "abstain", 4)],
        config={"chunker": "lines-v2"},
        tasks_sha256="other",
    )
    diff = evals.compare(before, after)
    assert diff.fixed == ["a"] and diff.broke == ["b", "z"] and diff.moved == [("c", 3, 1)]
    assert any("different questions" in w for w in diff.warnings)
    assert any("chunker" in w for w in diff.warnings)
    rows = {name: (x, y) for name, x, y in diff.rows}
    assert rows["abstain rate"] == (1.0, 0.0)


# ---- the command line --------------------------------------------------------------------


def invoke(runner, *args, code=0):
    out = runner.invoke(app, list(args))
    assert out.exit_code == code, out.output
    return out.output


def test_eval_commands(tmp_path, monkeypatch, edition_a):
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    invoke(runner, "eval", "run", code=1)  # nothing to ask yet, and it says how to start
    for pdf in sorted((FIXTURES / "corpus").glob("*.pdf")):
        invoke(runner, "add", str(pdf))
    first = invoke(runner, "eval", "run", "--tasks", str(TASKS), "--split", "all")
    assert "exact" in first and "missed:" in first and "abstain" in first
    holdout = invoke(runner, "eval", "run", "--tasks", str(TASKS), "--split", "holdout")
    assert "missed:" not in holdout  # holdout shows numbers only
    assert "compare with care" in invoke(runner, "eval", "compare")
    assert invoke(runner, "eval", "runs").count("run_") == 2

    work = invoke(runner, "add", str(edition_a), "--title", "Window functions").split()[-1]
    edition = invoke(runner, "editions", work).split()[0]
    anchor = invoke(runner, "pin", edition, "2", QUOTE).strip()
    assert "saved (exact" in invoke(
        runner, "eval", "add", "ROW_NUMBER()", "--anchor", anchor, "--kind", "exact"
    )
    invoke(runner, "eval", "add", "photosynthesis", "--kind", "abstain")
    assert "2 question(s)" in invoke(runner, "eval", "list")
    mine = invoke(runner, "eval", "run", "--split", "all")
    assert "(library, all, keywords only)" in mine and "missed:" not in mine


# ---- checked against ranx, an independent implementation ------------------------------------


def _ranx_inputs(ranks: dict[str, int | None]):
    """Turn {question: rank of the first right page, or None} into ranx qrels and a run."""
    qrels = {q: {"right": 1} for q in ranks}
    run = {}
    for q, rank in ranks.items():
        # Ten results scored 10 down to 1; the right page, if found, sits at its rank.
        run[q] = {
            ("right" if position == rank else f"wrong{position}"): float(11 - position)
            for position in range(1, 11)
        }
    return qrels, run


@pytest.mark.filterwarnings("ignore::SyntaxWarning", "ignore::DeprecationWarning")
@given(ranks=st.lists(st.one_of(st.none(), st.integers(1, 10)), min_size=1, max_size=40))
@settings(max_examples=40, deadline=None)
def test_hit_at_k_and_mrr_agree_with_ranx(ranks):
    ranx = pytest.importorskip("ranx")
    by_question = {f"q{i}": r for i, r in enumerate(ranks)}
    ours = evals.score([result(q, r) for q, r in by_question.items()])["overall"]
    qrels, run = _ranx_inputs(by_question)
    theirs = ranx.evaluate(
        ranx.Qrels(qrels), ranx.Run(run), ["hit_rate@1", "hit_rate@5", "hit_rate@10", "mrr@10"]
    )
    assert ours["hit@1"] == pytest.approx(theirs["hit_rate@1"], abs=1e-4)
    assert ours["hit@5"] == pytest.approx(theirs["hit_rate@5"], abs=1e-4)
    assert ours["hit@10"] == pytest.approx(theirs["hit_rate@10"], abs=1e-4)
    assert ours["mrr"] == pytest.approx(theirs["mrr@10"], abs=1e-4)


def test_paired_test_by_hand():
    assert evals.paired_p_value([0.5, 1.0], [0.5, 1.0]) == 1.0  # nothing changed
    # One question improved by 1: of the two sign flips, both are as extreme. p = 1.
    assert evals.paired_p_value([0.0], [1.0]) == 1.0
    # Five questions all improved by the same amount: only "all up" and "all down" are as
    # extreme as the real result, so p = 2 / 32.
    assert evals.paired_p_value([0.0] * 5, [1.0] * 5) == pytest.approx(2 / 32)


@pytest.mark.filterwarnings("ignore::SyntaxWarning", "ignore::DeprecationWarning")
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_paired_test_agrees_with_ranx(seed):
    ranx = pytest.importorskip("ranx")
    rng = random.Random(seed)
    before = {f"q{i}": rng.choice([None, 1, 2, 3, 5, 8]) for i in range(60)}
    after = {q: (rng.choice([1, 2]) if rng.random() < 0.3 else r) for q, r in before.items()}
    a = fake_run([result(q, r) for q, r in before.items()])
    b = fake_run([result(q, r) for q, r in after.items()])
    ours = evals.compare(a, b).paired["p"]
    qrels = ranx.Qrels(_ranx_inputs(before)[0])
    run_a = ranx.Run(_ranx_inputs(before)[1], name="before")
    run_b = ranx.Run(_ranx_inputs(after)[1], name="after")
    report = ranx.compare(
        qrels,
        runs=[run_a, run_b],
        metrics=["mrr@10"],
        stat_test="fisher",
        n_permutations=20_000,
        random_seed=seed,
    )
    theirs = report.to_dict()["after"]["comparisons"]["before"]["mrr@10"]
    assert ours == pytest.approx(theirs, abs=0.02)
