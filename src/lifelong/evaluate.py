"""Measuring search: fixed questions with known answers, scored the same way every time.

Without a benchmark, every change to search is a guess that "feels better". With one,
each change gets a number, and the number is compared with the last one before the
change is kept. The rules that make the number honest:

* **Questions come from you, not from the code.** A question is made from a citation you
  pinned yourself (``lib eval add "..." --anchor anc_...``), so the right answer is a fact
  about your library, not an opinion of the search engine.
* **A right answer is a page, not an edition.** A hit counts if it is from the right work
  and its page contains the quoted text, so re-importing a new edition does not break the
  question.
* **Some questions have no answer.** "Abstain" questions ask about things your library
  does not contain. The right result is nothing. A search that always answers something
  is guessing, and you would cite the guess.
* **When sources disagree, every side must be found.** A "conflict" question names two or
  more works that answer it differently. It only counts as found when *every* side is in
  the results, because an answer can only show a disagreement it retrieved. Blending two
  opposite pages into one average answer is the failure this guards against.
* **Tune on one part, check on another.** About one question in five is set aside as a
  *holdout*, chosen by a hash of its text so nobody picks it. Look at the dev part while
  you change things; run the holdout before you accept a change. If dev improves and
  holdout does not, you fitted the change to the questions, not to the problem.
* **Every run is kept, with its settings,** so "better than last month" can be checked.

Metrics (over the questions that have an answer):

* **Hit@k:** the share of questions with a right page somewhere in the first k results
  (for a conflict question, a right page for every side; with two sides, Hit@1 means
  they are results 1 and 2).
  This is "success at k", not "recall": recall would need every right page to be known.
* **MRR** (mean reciprocal rank): 1 if the first right page is result 1, 1/2 if it is
  result 2, ... 0 if it is not in the first 10. It rewards putting the answer on top.
* **Abstention rate:** the share of no-answer questions where search returned nothing.
* **Latency p50 / p95:** the typical and the slow-end time for one search, in milliseconds.

**Is a change real, or luck?** With a hundred questions, MRR can move a few points by
chance. ``compare`` runs a *paired randomization test* on the questions both runs asked:
if the change did nothing, each question's before and after scores are interchangeable,
so it swaps them at random many times and counts how often a difference at least as big
as the real one appears. That share is the p-value. Keep a change when the holdout
improves with p below 0.05. (``tests/test_eval.py`` checks these numbers against ranx.)
"""

import hashlib
import itertools
import json
import math
import random
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import anchors
from . import db as dbmod
from . import search as searching
from .clock import utc_now
from .ids import new_id

KINDS = ("exact", "words", "question", "meaning", "conflict", "abstain")  # abstain stays last
SPLITS = ("dev", "holdout")
DEPTH = 10  # how many results each question looks at
METRIC_NAMES = ("hit@1", "hit@5", "hit@10", "mrr")
SIGNIFICANT = 0.05  # keep a change only if p is below this
EXACT_UP_TO = 16  # questions that changed; beyond this, sample the swaps
ROUNDS = 20_000  # random swaps when sampling, with a fixed seed so results repeat


class EvalError(ValueError):
    """A question or a task file is malformed, or a run cannot be found."""


@dataclass
class Expect:
    """One acceptable answer. Every field that is set must hold for a hit to count."""

    title: str | None = None  # the work's title (used by shared task files)
    work_id: str | None = None  # the work's ID (used by questions made from your citations)
    file_page: int | None = None
    contains: str | None = None  # text that must be on the hit's page (spacing ignored)

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class Task:
    id: str
    query: str
    kind: str
    split: str
    expect: list[Expect] = field(default_factory=list)
    note: str = ""

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "query": self.query,
            "kind": self.kind,
            "split": self.split,
            "expect": [e.to_json() for e in self.expect],
            "note": self.note,
        }


@dataclass
class Run:
    id: str
    started_at: str
    source: str
    tasks_sha256: str
    split: str
    config: dict
    metrics: dict
    results: list[dict]
    benchmark: str = "search"  # or "answers" (answer_eval)


# ---- questions ----------------------------------------------------------------------------


def split_for(query: str) -> str:
    """Dev or holdout, decided by a hash of the question: stable, and nobody chooses."""
    digest = hashlib.sha256(" ".join(query.split()).lower().encode("utf-8")).hexdigest()
    return "holdout" if int(digest[:8], 16) % 5 == 0 else "dev"


def _expect_from(raw: object, where: str) -> Expect:
    if not isinstance(raw, dict):
        raise EvalError(f"{where}: each expected answer must be an object")
    unknown = set(raw) - {"title", "work_id", "file_page", "contains"}
    if unknown:
        raise EvalError(f"{where}: unknown field(s) {', '.join(sorted(unknown))}")
    expect = Expect(**raw)
    if not (expect.title or expect.work_id):
        raise EvalError(f"{where}: an expected answer needs a title or a work_id")
    if expect.file_page is None and not expect.contains:
        raise EvalError(f"{where}: an expected answer needs a file_page or contains")
    if expect.file_page is not None and (
        not isinstance(expect.file_page, int) or expect.file_page < 1
    ):
        raise EvalError(f"{where}: file_page must be a whole number from 1")
    return expect


def _task_from(raw: object, where: str) -> Task:
    if not isinstance(raw, dict):
        raise EvalError(f"{where}: each line must be a JSON object")
    unknown = set(raw) - {"id", "query", "kind", "split", "expect", "note"}
    if unknown:
        raise EvalError(f"{where}: unknown field(s) {', '.join(sorted(unknown))}")
    task_id, query = raw.get("id"), raw.get("query")
    if not isinstance(task_id, str) or not task_id.strip():
        raise EvalError(f"{where}: missing id")
    if not isinstance(query, str) or not query.strip():
        raise EvalError(f"{where}: missing query")
    kind = raw.get("kind", "words")
    if kind not in KINDS:
        raise EvalError(f"{where}: kind must be one of {', '.join(KINDS)}")
    split = raw.get("split") or split_for(query)
    if split not in SPLITS:
        raise EvalError(f"{where}: split must be dev or holdout")
    expect = [_expect_from(e, where) for e in raw.get("expect", [])]
    if kind == "abstain" and expect:
        raise EvalError(f"{where}: an abstain question has no expected answers")
    if kind != "abstain" and not expect:
        raise EvalError(f"{where}: give at least one expected answer")
    if kind == "conflict" and len(_sides(expect)) < 2:
        raise EvalError(f"{where}: a conflict question needs answers from two different works")
    return Task(task_id, query, kind, split, expect, raw.get("note", ""))


def _sides(expect: list[Expect]) -> set[str]:
    """The distinct works an answer list points at."""
    return {e.work_id or f"title:{e.title}" for e in expect}


def load_tasks(path: Path) -> list[Task]:
    """Read a JSON Lines task file: one question per line, blank lines ignored."""
    tasks, seen = [], set()
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        where = f"{Path(path).name} line {number}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EvalError(f"{where}: not valid JSON ({exc.msg})") from None
        task = _task_from(raw, where)
        if task.id in seen:
            raise EvalError(f"{where}: the id {task.id} is used twice")
        seen.add(task.id)
        tasks.append(task)
    if not tasks:
        raise EvalError(f"{Path(path).name} has no questions")
    return tasks


def library_tasks(conn: sqlite3.Connection, *, include_retired: bool = False) -> list[Task]:
    """Your own questions, saved in the library."""
    query = "SELECT * FROM eval_task"
    if not include_retired:
        query += " WHERE retired_at IS NULL"
    rows = conn.execute(query + " ORDER BY created_at, id").fetchall()
    return [
        Task(
            id=r["id"],
            query=r["query"],
            kind=r["kind"],
            split=r["split"],
            expect=[Expect(**e) for e in json.loads(r["expect_json"])],
            note=r["note"],
        )
        for r in rows
    ]


def add_task(
    conn: sqlite3.Connection,
    query: str,
    *,
    anchor_ids: list[str] | None = None,
    kind: str = "words",
    note: str = "",
) -> Task:
    """Save a question. Its answer is the page each citation points at (any edition).

    A conflict question takes one citation per side, from different works.
    """
    query = query.strip()
    anchor_ids = list(dict.fromkeys(anchor_ids or []))
    if not query:
        raise EvalError("the question is empty")
    if kind not in KINDS:
        raise EvalError(f"kind must be one of {', '.join(KINDS)}")
    expect: list[Expect] = []
    if kind == "abstain":
        if anchor_ids:
            raise EvalError("an abstain question has no answer, so it takes no --anchor")
    else:
        if not anchor_ids:
            raise EvalError("give the citation that answers it: --anchor anc_...")
        for anchor_id in anchor_ids:
            found = anchors.resolve(conn, anchor_id)
            if found.status != "ok":
                raise EvalError(f"citation {anchor_id} is {found.status}; pick one that opens")
            work_id = conn.execute(
                "SELECT work_id FROM edition WHERE id = ?", (found.edition_id,)
            ).fetchone()[0]
            expect.append(Expect(work_id=work_id, contains=found.quote))
        if kind == "conflict" and len(_sides(expect)) < 2:
            raise EvalError("a conflict question needs one --anchor in each of two different works")
    existing = conn.execute(
        "SELECT id FROM eval_task WHERE query = ? AND retired_at IS NULL", (query,)
    ).fetchone()
    if existing:
        raise EvalError(f"you already asked this: {existing[0]}")
    task = Task(new_id("question"), query, kind, split_for(query), expect, note)
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO eval_task (id, query, kind, split, expect_json, anchors_json, note,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task.id,
                task.query,
                task.kind,
                task.split,
                json.dumps([e.to_json() for e in expect], sort_keys=True),
                json.dumps(anchor_ids),
                note,
                utc_now(),
            ),
        )
    return task


def retire_task(conn: sqlite3.Connection, task_id: str) -> None:
    with dbmod.Transaction(conn):
        cur = conn.execute(
            "UPDATE eval_task SET retired_at = ? WHERE id = ? AND retired_at IS NULL",
            (utc_now(), task_id),
        )
        if cur.rowcount == 0:
            raise EvalError(f"no open question with id {task_id}")


def tasks_sha256(tasks: list[Task]) -> str:
    """A fingerprint of exactly which questions were asked, in any order."""
    canonical = json.dumps(
        sorted((t.to_json() for t in tasks), key=lambda t: t["id"]), sort_keys=True
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---- scoring ------------------------------------------------------------------------------


def _squash(text: str) -> str:
    return " ".join(text.split())


def is_right(hit: searching.Hit, expect: Expect, page_text: str) -> bool:
    if expect.title is not None and hit.title != expect.title:
        return False
    if expect.work_id is not None and hit.work_id != expect.work_id:
        return False
    if expect.file_page is not None and hit.file_page != expect.file_page:
        return False
    return not (expect.contains is not None and _squash(expect.contains) not in _squash(page_text))


def _answerable_here(conn: sqlite3.Connection, task: Task) -> bool:
    """False if every work this question points at has been deleted."""
    ids = [e.work_id for e in task.expect if e.work_id]
    if not ids or len(ids) < len(task.expect):
        return True
    return any(
        conn.execute("SELECT 1 FROM live_edition WHERE work_id = ?", (w,)).fetchone() for w in ids
    )


def ask(conn: sqlite3.Connection, task: Task, embedder=None) -> dict:
    """Run one question and record where (if anywhere) the first right page came."""
    started = time.perf_counter()
    try:
        hits = searching.search(conn, task.query, limit=DEPTH, embedder=embedder)
    except searching.SearchError:
        hits = []
    ms = (time.perf_counter() - started) * 1000
    # For most questions, any right page will do: rank = where the first one came.
    # For a conflict question, every side must be found. Its rank counts from where the
    # last side came, so that 1 means "the sides fill the top places" (with two sides,
    # results 1 and 2), and the same Hit@k and MRR apply.
    needed = _sides(task.expect) if task.kind == "conflict" else {"any"}
    found: dict[str, int] = {}
    for hit in hits:
        page = conn.execute("SELECT text FROM block WHERE id = ?", (hit.block_id,)).fetchone()
        for e in task.expect:
            side = (e.work_id or f"title:{e.title}") if task.kind == "conflict" else "any"
            if side not in found and is_right(hit, e, page["text"]):
                found[side] = hit.rank
        if len(found) == len(needed):
            break
    rank = max(found.values()) - (len(needed) - 1) if len(found) == len(needed) else None
    result = {
        "id": task.id,
        "query": task.query,
        "kind": task.kind,
        "split": task.split,
        "status": "scored",
        "rank": rank,
        "hits": len(hits),
        "exact_hits": sum(h.exact for h in hits),
        "ms": round(ms, 3),
        "top": [f"{h.title} p.{h.file_page}" for h in hits[:3]],
    }
    if task.kind == "conflict":
        result["sides"] = [len(found), len(needed)]
    return result


def _percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least p% of values at or below."""
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(math.ceil(p / 100 * len(ordered)) - 1, 0)], 3)


def _ranked(results: list[dict]) -> dict:
    n = len(results)
    if n == 0:
        return {"tasks": 0}

    def share(k: int) -> float:
        return round(sum(r["rank"] is not None and r["rank"] <= k for r in results) / n, 4)

    mrr = sum(1 / r["rank"] for r in results if r["rank"]) / n
    return {
        "tasks": n,
        "hit@1": share(1),
        "hit@5": share(5),
        "hit@10": share(10),
        "mrr": round(mrr, 4),
    }


def score(results: list[dict]) -> dict:
    scored = [r for r in results if r["status"] == "scored"]
    answerable = [r for r in scored if r["kind"] != "abstain"]
    abstain = [r for r in scored if r["kind"] == "abstain"]
    metrics = {"overall": _ranked(answerable), "by_kind": {}}
    for kind in KINDS[:-1]:
        group = [r for r in answerable if r["kind"] == kind]
        if group:
            metrics["by_kind"][kind] = _ranked(group)
    metrics["abstain"] = {
        "tasks": len(abstain),
        "rate": round(sum(r["hits"] == 0 for r in abstain) / len(abstain), 4) if abstain else None,
    }
    times = [r["ms"] for r in scored]
    metrics["latency_ms"] = {"p50": _percentile(times, 50), "p95": _percentile(times, 95)}
    metrics["skipped"] = sum(r["status"] != "scored" for r in results)
    return metrics


def config(conn: sqlite3.Connection, embedder=None) -> dict:
    """The settings that decide the score, saved with every run."""
    meaning = {}
    if embedder is not None:
        meaning = {
            "meaning_model": embedder.name,
            "min_similarity": searching.MIN_SIMILARITY,
            "rrf_k": searching.RRF_K,
        }
        reranker = getattr(embedder, "reranker", None)
        if reranker is not None:
            meaning |= {
                "reranker": reranker.name,
                "rescue_floor": searching.RESCUE_FLOOR,
                "rescue_min": searching.RESCUE_MIN,
                "rescue_candidates": searching.RESCUE_CANDIDATES,
            }
    return {
        **meaning,
        "search": "fts5-bm25+literal"
        + ("+meaning-rrf" if embedder is not None else "")
        + ("+rescue" if getattr(embedder, "reranker", None) is not None else ""),
        "chunker": searching.CHUNKER,
        "target_chars": searching.TARGET_CHARS,
        "candidates": searching.CANDIDATES,
        "depth": DEPTH,
        "works": conn.execute("SELECT count(DISTINCT work_id) FROM live_edition").fetchone()[0],
        "passages": conn.execute("SELECT count(*) FROM passage_span").fetchone()[0],
    }


def run(
    conn: sqlite3.Connection,
    tasks: list[Task],
    *,
    source: str = "library",
    split: str = "dev",
    embedder=None,
) -> Run:
    """Ask every question in ``split`` (dev, holdout or all), score, and save the run."""
    if split not in (*SPLITS, "all"):
        raise EvalError("split must be dev, holdout or all")
    chosen = [t for t in tasks if split == "all" or t.split == split]
    if not chosen:
        raise EvalError(f"no {split} questions to ask")
    searching.sync(conn)  # build the index first, so its cost is not timed as a search
    results = []
    for task in chosen:
        if _answerable_here(conn, task):
            results.append(ask(conn, task, embedder))
        else:
            results.append({"id": task.id, "kind": task.kind, "status": "skipped"})
    result = Run(
        id=new_id("eval_run"),
        started_at=utc_now(),
        source=source,
        tasks_sha256=tasks_sha256(chosen),
        split=split,
        config=config(conn, embedder),
        metrics=score(results),
        results=results,
    )
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO eval_run (id, started_at, source, tasks_sha256, split, config_json,"
            " metrics_json, results_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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


# ---- past runs ----------------------------------------------------------------------------


def _run_from(row: sqlite3.Row) -> Run:
    return Run(
        id=row["id"],
        started_at=row["started_at"],
        source=row["source"],
        tasks_sha256=row["tasks_sha256"],
        split=row["split"],
        config=json.loads(row["config_json"]),
        metrics=json.loads(row["metrics_json"]),
        results=json.loads(row["results_json"]),
        benchmark=row["benchmark"],
    )


def runs(conn: sqlite3.Connection) -> list[Run]:
    """Every saved run, oldest first."""
    rows = conn.execute("SELECT * FROM eval_run ORDER BY started_at, rowid").fetchall()
    return [_run_from(r) for r in rows]


def get_run(conn: sqlite3.Connection, run_id: str) -> Run:
    row = conn.execute("SELECT * FROM eval_run WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise EvalError(f"no run with id {run_id}")
    return _run_from(row)


@dataclass
class Comparison:
    before: Run
    after: Run
    rows: list[tuple[str, float | None, float | None]]  # (metric, before, after)
    fixed: list[str]  # questions missed before and found now
    broke: list[str]  # questions found before and missed now
    moved: list[tuple[str, int, int]]  # found both times, at a different rank
    warnings: list[str]
    paired: dict = field(default_factory=dict)  # MRR on shared questions, and its p-value


def compare(before: Run, after: Run) -> Comparison:
    rows: list[tuple[str, float | None, float | None]] = []
    for scope, a, b in [("overall", before.metrics["overall"], after.metrics["overall"])] + [
        (kind, before.metrics["by_kind"].get(kind, {}), after.metrics["by_kind"].get(kind, {}))
        for kind in KINDS[:-1]
    ]:
        for name in METRIC_NAMES:
            if name in a or name in b:
                label = name if scope == "overall" else f"{scope} {name}"
                rows.append((label, a.get(name), b.get(name)))
    rows.append(
        ("abstain rate", before.metrics["abstain"]["rate"], after.metrics["abstain"]["rate"])
    )
    rows.append(("p95 ms", before.metrics["latency_ms"]["p95"], after.metrics["latency_ms"]["p95"]))

    old = {r["id"]: r for r in before.results if r["status"] == "scored"}
    new = {r["id"]: r for r in after.results if r["status"] == "scored"}
    fixed, broke, moved = [], [], []
    for task_id in sorted(old.keys() & new.keys()):
        a, b = old[task_id], new[task_id]
        if a["kind"] == "abstain":
            if (a["hits"] == 0) != (b["hits"] == 0):
                (fixed if b["hits"] == 0 else broke).append(task_id)
        elif a["rank"] is None and b["rank"] is not None:
            fixed.append(task_id)
        elif a["rank"] is not None and b["rank"] is None:
            broke.append(task_id)
        elif a["rank"] != b["rank"]:
            moved.append((task_id, a["rank"], b["rank"]))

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
    shared = [t for t in sorted(old.keys() & new.keys()) if old[t]["kind"] != "abstain"]
    a_rr = [reciprocal_rank(old[t]["rank"]) for t in shared]
    b_rr = [reciprocal_rank(new[t]["rank"]) for t in shared]
    paired = {
        "questions": len(shared),
        "mrr_before": round(sum(a_rr) / len(shared), 4) if shared else None,
        "mrr_after": round(sum(b_rr) / len(shared), 4) if shared else None,
        "p": round(paired_p_value(a_rr, b_rr), 4) if shared else None,
    }
    return Comparison(before, after, rows, fixed, broke, moved, warnings, paired)


def reciprocal_rank(rank: int | None) -> float:
    return 1 / rank if rank else 0.0


def paired_p_value(before: list[float], after: list[float]) -> float:
    """Two-sided paired randomization test of mean(after - before).

    Under "the change did nothing", each question's difference is as likely to be
    negative as positive. Flip the signs every possible way (or, when many questions
    changed, ``ROUNDS`` random ways with a fixed seed) and return the share of flips whose
    total is at least as far from zero as the real one.
    """
    diffs = [b - a for a, b in zip(before, after, strict=True) if b != a]
    observed = abs(sum(diffs))
    if observed == 0:
        return 1.0
    tolerance = 1e-12
    if len(diffs) <= EXACT_UP_TO:
        flips = list(itertools.product((1, -1), repeat=len(diffs)))
        extreme = sum(
            abs(sum(sign * d for sign, d in zip(signs, diffs, strict=True))) >= observed - tolerance
            for signs in flips
        )
        return extreme / len(flips)
    rng = random.Random(0)
    extreme = sum(
        abs(sum(d if rng.random() < 0.5 else -d for d in diffs)) >= observed - tolerance
        for _ in range(ROUNDS)
    )
    return (extreme + 1) / (ROUNDS + 1)
