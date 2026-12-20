"""The study plan: a read-only snapshot, linked to sources only by you."""

import copy
import json
import sqlite3
from pathlib import Path

import pytest

from lifelong import anchors
from lifelong import plan as plans

SAMPLE = Path(__file__).parent / "fixtures" / "plan-sample.json"
QUOTE = "Use ROW_NUMBER() to assign one position to each row."


def write_plan(tmp_path, change):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_import_is_idempotent(lib):
    first = plans.import_plan(lib.conn, SAMPLE)
    assert (first.status, first.months, first.resources, first.concepts) == ("imported", 2, 3, 6)
    second = plans.import_plan(lib.conn, SAMPLE)
    assert (second.status, second.snapshot_id) == ("reused", first.snapshot_id)
    assert lib.conn.execute("SELECT count(*) FROM plan_concept").fetchone()[0] == 6


def test_new_plan_version_is_a_new_snapshot(lib, tmp_path):
    old = plans.import_plan(lib.conn, SAMPLE)
    plans.log(lib.conn, "M01-C01", "read")
    newer = write_plan(tmp_path, lambda d: d["manifest"].update(sha256="2" * 64))
    new = plans.import_plan(lib.conn, newer)
    assert new.snapshot_id != old.snapshot_id
    assert plans.current_snapshot(lib.conn) == new.snapshot_id
    # what you studied under the old plan is still recorded against the old plan
    assert lib.conn.execute("SELECT snapshot_id FROM study_event").fetchone()[0] == old.snapshot_id


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["manifest"].update(concepts=99), "promises 99 concepts"),
        (lambda d: d["concepts"].append(copy.deepcopy(d["concepts"][0])), "appears twice"),
        (lambda d: d["concepts"][0].update(slot="M09-Z"), "unknown slot"),
        (lambda d: d["concepts"][0].update(tier="expert"), "unknown tier"),
        (lambda d: d["resources"][0].update(month=7), "unknown month"),
        (lambda d: d.pop("months"), "no 'months' section"),
    ],
)
def test_bad_plans_are_refused_whole(lib, tmp_path, change, message):
    def mutate(d):
        change(d)
        if "concepts" in d and message != "promises 99 concepts":
            d["manifest"]["concepts"] = len(d["concepts"])

    with pytest.raises(plans.PlanError, match=message):
        plans.import_plan(lib.conn, write_plan(tmp_path, mutate))
    assert lib.conn.execute("SELECT count(*) FROM plan_snapshot").fetchone()[0] == 0


def test_not_json_is_refused(lib, tmp_path):
    bad = tmp_path / "plan.json"
    bad.write_text("{ not json", encoding="utf-8")
    with pytest.raises(plans.PlanError, match="not a readable JSON"):
        plans.import_plan(lib.conn, bad)


def test_states_come_from_what_happened(lib, edition_a):
    plans.import_plan(lib.conn, SAMPLE)
    states = {r["slot"]: r["state"] for r in plans.month(lib.conn, 1)["resources"]}
    assert states == {"M01-A": "planned", "M01-B": "planned"}

    a = lib.add_file(edition_a)
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    plans.link(lib.conn, "M01-A", a.work_id, anchor_id)
    plans.log(lib.conn, "M01-C03", "practice", result="hard", occurred_at="2026-12-20T18:00+05:30")

    month = plans.month(lib.conn, 1)
    states = {r["slot"]: r["state"] for r in month["resources"]}
    assert states == {"M01-A": "linked", "M01-B": "started"}
    assert month["resources"][0]["links"][0]["anchor_id"] == anchor_id

    lib.delete_work(a.work_id)
    states = {r["slot"]: r["state"] for r in plans.month(lib.conn, 1)["resources"]}
    assert states["M01-A"] == "planned"  # a deleted source no longer counts


def test_linking_is_checked(lib, edition_a, edition_b):
    plans.import_plan(lib.conn, SAMPLE)
    a = lib.add_file(edition_a)
    other = lib.add_file(edition_b)  # a separate work
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    with pytest.raises(plans.PlanError, match="no assignment"):
        plans.link(lib.conn, "M99-A", a.work_id)
    with pytest.raises(plans.PlanError, match="no live work"):
        plans.link(lib.conn, "M01-A", "wrk_missing")
    with pytest.raises(plans.PlanError, match="is not from work"):
        plans.link(lib.conn, "M01-A", other.work_id, anchor_id)
    first = plans.link(lib.conn, "M01-A", a.work_id)
    assert plans.link(lib.conn, "M01-A", a.work_id) == first  # linking twice is harmless


def test_study_events_are_checked_and_permanent(lib):
    plans.import_plan(lib.conn, SAMPLE)
    with pytest.raises(plans.PlanError, match="no concept"):
        plans.log(lib.conn, "M99-C01", "read")
    with pytest.raises(plans.PlanError, match="unknown kind"):
        plans.log(lib.conn, "M01-C01", "skim")
    with pytest.raises(plans.PlanError, match="result must be"):
        plans.log(lib.conn, "M01-C01", "recall", result="perfect")
    plans.log(lib.conn, "M01-C01", "recall", result="ok")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE study_event SET result = 'easy'")
    with pytest.raises(sqlite3.IntegrityError, match="permanent"):
        lib.conn.execute("DELETE FROM study_event")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        lib.conn.execute("UPDATE plan_concept SET name = 'rewritten'")


def test_progress_and_search(lib):
    plans.import_plan(lib.conn, SAMPLE)
    plans.log(lib.conn, "M01-C01", "read")
    plans.log(lib.conn, "M01-C01", "recall")
    rows = {r["month"]: r for r in plans.progress(lib.conn)}
    assert (rows[1]["concepts"], rows[1]["master"], rows[1]["touched"]) == (4, 2, 1)
    assert (rows[2]["concepts"], rows[2]["touched"]) == (2, 0)

    assert [c["id"] for c in plans.find_concepts(lib.conn, "group by")] == ["M01-C03", "M02-C02"]
    # % and _ are matched literally, not as SQL wildcards
    assert [c["id"] for c in plans.find_concepts(lib.conn, "%")] == ["M01-C04"]
    assert [c["id"] for c in plans.find_concepts(lib.conn, "_")] == ["M01-C01"]


def test_nothing_imported_yet(lib):
    with pytest.raises(plans.PlanError, match="no plan imported"):
        plans.month(lib.conn, 1)
