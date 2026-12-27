"""Measuring answers: the same fixed questions, asked of a model, scored the same way.

The search benchmark (``evaluate``) asks whether the right page comes back. This one asks
what a reader actually gets from ``lib ask``: a short answer that cites quotes. A good
answer, for a question your library covers, is one that

* **answers** (the model does not give up when the quotes hold the answer);
* **cites the right page**, so you can check it (for a disagreement, cites every side);
* **passes every check**: each sentence names its quotes, cites only quotes it was given,
  and anything in quotation marks is really in the quote.

For a question your library does not cover, the only good answer is none: search finds
nothing, or the model replies ``NOT COVERED``.

Each question scores 1 when its answer is good in that sense, else 0. The score of a run
is the share of 1s, over every question asked, covered or not, so a model that always
gives up and a model that always answers both score badly. Two runs are compared with
the same paired randomization test as search, on the questions both asked.

Only questions in plain words are asked (kinds ``question``, ``conflict`` and
``abstain``). Exact words and short phrases are look-ups, and the search benchmark already
measures them.

The answers written for a run are kept inside the run, not with the answers you asked
for yourself: they are tests, not your questions. A run also records how often the right
page was among the quotes the model saw, so a low score can be traced to search or to
the model.
"""

import hashlib
import json
import sqlite3
import time

from . import answers, models
from . import db as dbmod
from . import evaluate as evals
from . import search as searching
from .clock import utc_now
from .ids import new_id

ASKED_KINDS = ("question", "conflict", "abstain")
CHECKER = "answers-v5"  # bump when the checks in answers.check change


def _given(conn: sqlite3.Connection, task: evals.Task, quotes: list[answers.Quote]) -> set:
    """Which of the task's answers (or, for a conflict, which sides) these quotes hold."""
    found = set()
    for q in quotes:
        page = conn.execute("SELECT text FROM block WHERE id = ?", (q.hit.block_id,)).fetchone()
        for e in task.expect:
            if evals.is_right(q.hit, e, page["text"]):
                found.add((e.work_id or f"title:{e.title}") if task.kind == "conflict" else "any")
    return found


def ask(conn: sqlite3.Connection, task: evals.Task, choice: models.Choice, embedder=None) -> dict:
    """Ask one question of the model and score what comes back."""
    started = time.perf_counter()
    try:
        answer = answers.ask(conn, task.query, choice, embedder=embedder, record=False)
    except answers.NoReply as exc:
        # The model answered with nothing: a bad answer, never an honest "not covered".
        return {
            "id": task.id, "query": task.query, "kind": task.kind, "split": task.split,
            "status": "scored", "outcome": "no reply", "good": 0, "given_right": 0,
            "cited_right": 0, "sentences": 0, "unsupported": 0, "problems": [str(exc)],
            "withheld": 0, "quotes": [], "cited": [], "text": "", "note": str(exc),
            "settings": {}, "input_tokens": None, "output_tokens": None,
            "seconds": round(time.perf_counter() - started, 3),
        }  # fmt: skip
    except answers.AnswerError as exc:
        if isinstance(exc.__cause__, models.ModelError):
            raise evals.EvalError(f"the model failed on {task.id!r}: {exc}") from exc
        # Nothing it found may go to this model: not a fault of the model or of search.
        return {"id": task.id, "query": task.query, "kind": task.kind, "status": "withheld"}
    seconds = time.perf_counter() - started

    needed = evals._sides(task.expect) if task.kind == "conflict" else {"any"}
    given = _given(conn, task, answer.quotes) if task.expect else set()
    cited = _given(conn, task, answer.cited) if task.expect else set()
    sentences = len(answer.sentences)
    unsupported = len(answer.unsupported)
    if not answer.quotes:
        outcome = "nothing found"
    elif answer.abstained:
        outcome = "not covered"
    else:
        outcome = "answered"
    if task.kind == "abstain":
        good = outcome != "answered"
    else:
        good = outcome == "answered" and cited >= needed and unsupported == 0
    reply = answer.reply
    return {
        "id": task.id,
        "query": task.query,
        "kind": task.kind,
        "split": task.split,
        "status": "scored",
        "outcome": outcome,
        "good": int(good),
        "given_right": int(bool(task.expect) and given >= needed),
        "cited_right": int(bool(task.expect) and cited >= needed),
        "sentences": sentences,
        "unsupported": unsupported,
        "problems": [s.problem for s in answer.unsupported],
        "withheld": answer.withheld,
        "quotes": [f"{q.hit.title} p.{q.hit.file_page}" for q in answer.quotes],
        "cited": [q.number for q in answer.cited],
        "text": reply.text if reply else "",
        "note": reply.note if reply else "",
        "settings": reply.settings if reply else {},
        "input_tokens": reply.input_tokens if reply else None,
        "output_tokens": reply.output_tokens if reply else None,
        "seconds": round(seconds, 3),
    }


def _share(results: list[dict], key: str) -> float | None:
    return round(sum(r[key] for r in results) / len(results), 4) if results else None


def _group(results: list[dict]) -> dict:
    if not results:
        return {"tasks": 0}
    sentences = sum(r["sentences"] for r in results)
    return {
        "tasks": len(results),
        "good": _share(results, "good"),
        "answered": round(sum(r["outcome"] == "answered" for r in results) / len(results), 4),
        "right_page_given": _share(results, "given_right"),
        "right_page_cited": _share(results, "cited_right"),
        "checked_sentences": (
            round(1 - sum(r["unsupported"] for r in results) / sentences, 4) if sentences else None
        ),
    }


def score(results: list[dict]) -> dict:
    scored = [r for r in results if r["status"] == "scored"]
    covered = [r for r in scored if r["kind"] != "abstain"]
    uncovered = [r for r in scored if r["kind"] == "abstain"]
    metrics = {
        "score": _share(scored, "good"),
        "overall": _group(covered),
        "by_kind": {k: _group([r for r in covered if r["kind"] == k]) for k in ASKED_KINDS[:-1]},
        "abstain": {
            "tasks": len(uncovered),
            "rate": _share(uncovered, "good"),
            "search_found_nothing": (
                round(sum(r["outcome"] == "nothing found" for r in uncovered) / len(uncovered), 4)
                if uncovered
                else None
            ),
        },
        "seconds": {
            "p50": evals._percentile([r["seconds"] for r in scored], 50),
            "p95": evals._percentile([r["seconds"] for r in scored], 95),
        },
        "tokens": {
            "input": sum(r["input_tokens"] or 0 for r in scored),
            "output": sum(r["output_tokens"] or 0 for r in scored),
        },
        "withheld": sum(r["status"] == "withheld" for r in results),
        "no_reply": sum(r["outcome"] == "no reply" for r in scored),
        "skipped": sum(r["status"] == "skipped" for r in results),
    }
    metrics["by_kind"] = {k: v for k, v in metrics["by_kind"].items() if v["tasks"]}
    return metrics


def config(conn: sqlite3.Connection, choice: models.Choice, embedder=None) -> dict:
    """The settings that decide the score, saved with every run."""
    return {
        **evals.config(conn, embedder),
        "benchmark": "answers",
        "provider": choice.provider,
        "model": choice.model,
        "destination": models.destination(choice),
        "pages": answers.TOP_PAGES,
        "quote_chars": answers.QUOTE_CHARS,
        "max_tokens": answers.MAX_TOKENS,
        "system_sha256": hashlib.sha256(answers.SYSTEM.encode("utf-8")).hexdigest()[:16],
        "checker": CHECKER,
    }


def chosen(tasks: list[evals.Task], split: str) -> list[evals.Task]:
    if split not in (*evals.SPLITS, "all"):
        raise evals.EvalError("split must be dev, holdout or all")
    return [t for t in tasks if t.kind in ASKED_KINDS and (split == "all" or t.split == split)]


def run(
    conn: sqlite3.Connection,
    tasks: list[evals.Task],
    choice: models.Choice,
    *,
    source: str = "library",
    split: str = "dev",
    embedder=None,
    progress=None,
) -> evals.Run:
    """Ask every plain-words question in ``split`` of ``choice``, score, and save the run.

    If the model fails (unreachable, refused key), the run stops and nothing is saved: a
    half-finished run would compare unfairly with a whole one.
    """
    asked = chosen(tasks, split)
    if not asked:
        raise evals.EvalError(f"no {split} questions in plain words to ask")
    searching.sync(conn)
    results = []
    for i, task in enumerate(asked, start=1):
        if evals._answerable_here(conn, task):
            results.append(ask(conn, task, choice, embedder))
        else:
            results.append({"id": task.id, "kind": task.kind, "status": "skipped"})
        if progress:
            progress(i, len(asked))
    scored = [r for r in results if r["status"] == "scored"]
    settings = next((r["settings"] for r in scored if r["settings"]), {})
    result = evals.Run(
        id=new_id("eval_run"),
        started_at=utc_now(),
        source=source,
        tasks_sha256=evals.tasks_sha256(asked),
        split=split,
        config={**config(conn, choice, embedder), "model_settings": settings},
        metrics=score(results),
        results=results,
    )
    notes = sorted({r["note"] for r in scored if r["note"]})
    if notes:
        result.metrics["notes"] = notes  # e.g. a cloud model that fell back to another
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO eval_run (id, started_at, source, tasks_sha256, split, config_json,"
            " metrics_json, results_json, benchmark) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'answers')",
            (
                result.id,
                result.started_at,
                result.source,
                result.tasks_sha256,
                result.split,
                json.dumps(result.config, sort_keys=True),
                json.dumps(result.metrics, sort_keys=True),
                json.dumps(result.results, sort_keys=True),
            ),
        )
    return result


def compare(before: evals.Run, after: evals.Run) -> evals.Comparison:
    """Every metric side by side, which questions changed, and a paired test on the score."""
    rows: list[tuple[str, float | None, float | None]] = [
        ("score", before.metrics["score"], after.metrics["score"])
    ]
    for scope in ("overall", *ASKED_KINDS[:-1]):
        a = (
            before.metrics["overall"]
            if scope == "overall"
            else before.metrics["by_kind"].get(scope, {})
        )
        b = (
            after.metrics["overall"]
            if scope == "overall"
            else after.metrics["by_kind"].get(scope, {})
        )
        for name in (
            "good",
            "answered",
            "right_page_given",
            "right_page_cited",
            "checked_sentences",
        ):
            if name in a or name in b:
                label = name if scope == "overall" else f"{scope} {name}"
                rows.append((label, a.get(name), b.get(name)))
    rows.append(
        ("abstain rate", before.metrics["abstain"]["rate"], after.metrics["abstain"]["rate"])
    )
    rows.append(("p95 seconds", before.metrics["seconds"]["p95"], after.metrics["seconds"]["p95"]))

    old = {r["id"]: r for r in before.results if r["status"] == "scored"}
    new = {r["id"]: r for r in after.results if r["status"] == "scored"}
    shared = sorted(old.keys() & new.keys())
    fixed = [t for t in shared if not old[t]["good"] and new[t]["good"]]
    broke = [t for t in shared if old[t]["good"] and not new[t]["good"]]

    warnings = []
    if before.tasks_sha256 != after.tasks_sha256:
        warnings.append("the two runs asked different questions; compare with care")
    if before.split != after.split:
        warnings.append(f"different parts: {before.split} before, {after.split} after")
    changed = sorted(
        k
        for k in before.config.keys() | after.config.keys()
        if before.config.get(k) != after.config.get(k)
    )
    if changed:
        warnings.append("settings changed: " + ", ".join(changed))
    a_good = [float(old[t]["good"]) for t in shared]
    b_good = [float(new[t]["good"]) for t in shared]
    paired = {
        "questions": len(shared),
        "score_before": round(sum(a_good) / len(shared), 4) if shared else None,
        "score_after": round(sum(b_good) / len(shared), 4) if shared else None,
        "p": round(evals.paired_p_value(a_good, b_good), 4) if shared else None,
    }
    return evals.Comparison(before, after, rows, fixed, broke, [], warnings, paired)
