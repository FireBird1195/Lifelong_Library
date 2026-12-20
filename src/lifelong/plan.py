"""Your study plan: import it, link it to sources, and log what you actually studied.

The plan is a *snapshot*: a read-only copy of one version of your plan, identified by the
hash of the plan document it came from. Importing the same version again changes nothing.
A new version of the plan becomes a new snapshot beside the old one, so the history of
what you studied under the old plan stays intact.

The plan never proves anything about a source. "Month 3 says to read chapter 5 of this
book for window functions" is an intention. Only an anchor in the archive is evidence.
So the plan and the archive meet in one place, ``plan_link``, and only when you link them.

Progress is never stored as a status field. It is computed from what happened:

* planned:  nothing linked or logged yet
* linked:   you chose the work you will study it from
* started:  you logged at least one study event for one of its concepts
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import db as dbmod
from .clock import stored_moment, utc_now
from .ids import new_id

TIERS = ("master", "working", "awareness")
EVENT_KINDS = ("read", "practice", "recall")
RESULTS = ("easy", "ok", "hard", "failed")


class PlanError(ValueError):
    """The plan file is not in the expected shape, or a reference does not exist."""


@dataclass
class ImportReceipt:
    snapshot_id: str
    status: str  # imported | reused
    months: int
    resources: int
    concepts: int


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PlanError(message)


def validate(data: dict) -> None:
    """Check the plan file thoroughly before writing anything."""
    _require(isinstance(data, dict), "the plan file must be a JSON object")
    for key in ("manifest", "months", "resources", "concepts"):
        _require(key in data, f"the plan file has no {key!r} section")
    manifest = data["manifest"]
    for key in ("source", "sha256"):
        _require(isinstance(manifest.get(key), str) and manifest[key], f"manifest.{key} is missing")
    expected = {
        "months": manifest.get("months"),
        "resources": manifest.get("resource_slots"),
        "concepts": manifest.get("concepts"),
    }
    for section, count in expected.items():
        if count is not None:
            _require(
                len(data[section]) == count,
                f"manifest promises {count} {section} but the file has {len(data[section])}",
            )

    months = set()
    for m in data["months"]:
        _require(isinstance(m.get("month"), int) and m["month"] >= 1, f"bad month entry {m!r}")
        _require(bool(m.get("title")), f"month {m['month']} has no title")
        _require(m["month"] not in months, f"month {m['month']} appears twice")
        months.add(m["month"])

    slots = set()
    for r in data["resources"]:
        _require(bool(r.get("slot")) and bool(r.get("label")), f"bad resource entry {r!r}")
        _require(r["slot"] not in slots, f"resource slot {r['slot']} appears twice")
        _require(r.get("month") in months, f"resource {r['slot']} names unknown month")
        slots.add(r["slot"])

    ids = set()
    for c in data["concepts"]:
        _require(bool(c.get("id")) and bool(c.get("name")), f"bad concept entry {c!r}")
        _require(c["id"] not in ids, f"concept {c['id']} appears twice")
        _require(c.get("slot") in slots, f"concept {c['id']} names unknown slot {c.get('slot')}")
        _require(c.get("tier") in TIERS, f"concept {c['id']} has unknown tier {c.get('tier')!r}")
        ids.add(c["id"])


def import_plan(conn: sqlite3.Connection, path: Path) -> ImportReceipt:
    """Import a plan JSON file as a snapshot. Importing the same plan twice is harmless."""
    raw = Path(path).read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PlanError(f"not a readable JSON file: {exc}") from exc
    validate(data)
    manifest = data["manifest"]
    sizes = (len(data["months"]), len(data["resources"]), len(data["concepts"]))

    existing = conn.execute(
        "SELECT id FROM plan_snapshot WHERE source_sha256 = ?", (manifest["sha256"],)
    ).fetchone()
    if existing is not None:
        return ImportReceipt(existing["id"], "reused", *sizes)

    snapshot_id = new_id("plan")
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO plan_snapshot (id, source_name, source_sha256, file_sha256,"
            " manifest_json, imported_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                snapshot_id,
                manifest["source"],
                manifest["sha256"],
                hashlib.sha256(raw).hexdigest(),
                json.dumps(manifest, sort_keys=True),
                utc_now(),
            ),
        )
        conn.executemany(
            "INSERT INTO plan_month (snapshot_id, month, title, goal, career, line)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    snapshot_id,
                    m["month"],
                    m["title"],
                    m.get("goal") or "",
                    m.get("career") or "",
                    m.get("line"),
                )
                for m in data["months"]
            ],
        )
        conn.executemany(
            "INSERT INTO plan_resource (snapshot_id, slot, month, letter, label, url, route,"
            " line) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    snapshot_id,
                    r["slot"],
                    r["month"],
                    r.get("letter") or "",
                    r["label"],
                    r.get("url") or "",
                    r.get("route") or "",
                    r.get("line"),
                )
                for r in data["resources"]
            ],
        )
        conn.executemany(
            "INSERT INTO plan_concept (snapshot_id, id, slot, position, name, tier, line)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    snapshot_id,
                    c["id"],
                    c["slot"],
                    c.get("position") or 0,
                    c["name"],
                    c["tier"],
                    c.get("line"),
                )
                for c in data["concepts"]
            ],
        )
    return ImportReceipt(snapshot_id, "imported", *sizes)


def current_snapshot(conn: sqlite3.Connection) -> str:
    """The most recently imported plan."""
    row = conn.execute(
        "SELECT id FROM plan_snapshot ORDER BY imported_at DESC, rowid DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise PlanError("no plan imported yet; run: lib plan import path/to/plan.json")
    return row["id"]


def link(conn: sqlite3.Connection, slot: str, work_id: str, anchor_id: str | None = None) -> str:
    """Say that an assignment will be studied from a work (optionally an exact passage)."""
    snapshot_id = current_snapshot(conn)
    _require(
        conn.execute(
            "SELECT 1 FROM plan_resource WHERE snapshot_id = ? AND slot = ?", (snapshot_id, slot)
        ).fetchone()
        is not None,
        f"no assignment {slot} in the current plan",
    )
    _require(
        conn.execute("SELECT 1 FROM live_edition WHERE work_id = ? LIMIT 1", (work_id,)).fetchone()
        is not None,
        f"no live work {work_id}",
    )
    if anchor_id is not None:
        row = conn.execute(
            "SELECT e.work_id FROM anchor a JOIN block b ON b.id = a.block_id"
            " JOIN rendition r ON r.id = b.rendition_id JOIN edition e ON e.id = r.edition_id"
            " WHERE a.id = ?",
            (anchor_id,),
        ).fetchone()
        _require(row is not None, f"no anchor {anchor_id}")
        _require(row["work_id"] == work_id, f"anchor {anchor_id} is not from work {work_id}")
    link_id = new_id("link")
    with dbmod.Transaction(conn):
        cur = conn.execute(
            "INSERT OR IGNORE INTO plan_link (id, snapshot_id, slot, work_id, anchor_id,"
            " linked_at) VALUES (?, ?, ?, ?, ?, ?)",
            (link_id, snapshot_id, slot, work_id, anchor_id, utc_now()),
        )
    if cur.rowcount == 0:  # already linked: return the existing link
        return conn.execute(
            "SELECT id FROM plan_link WHERE snapshot_id = ? AND slot = ? AND work_id = ?"
            " AND coalesce(anchor_id, '') = ?",
            (snapshot_id, slot, work_id, anchor_id or ""),
        ).fetchone()["id"]
    return link_id


def log(
    conn: sqlite3.Connection,
    concept_id: str,
    kind: str,
    *,
    result: str | None = None,
    note: str = "",
    occurred_at: datetime | str | None = None,
) -> str:
    """Record that you read, practised or recalled a concept."""
    _require(kind in EVENT_KINDS, f"unknown kind {kind!r}; use one of {', '.join(EVENT_KINDS)}")
    _require(result is None or result in RESULTS, f"result must be one of {', '.join(RESULTS)}")
    snapshot_id = current_snapshot(conn)
    _require(
        conn.execute(
            "SELECT 1 FROM plan_concept WHERE snapshot_id = ? AND id = ?",
            (snapshot_id, concept_id),
        ).fetchone()
        is not None,
        f"no concept {concept_id} in the current plan",
    )
    when, tz = stored_moment(occurred_at)
    event_id = new_id("event")
    with dbmod.Transaction(conn):
        conn.execute(
            "INSERT INTO study_event (id, snapshot_id, concept_id, kind, result, note,"
            " occurred_at, occurred_tz, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (event_id, snapshot_id, concept_id, kind, result, note, when, tz, utc_now()),
        )
    return event_id


# ---- reading --------------------------------------------------------------------------


def month(conn: sqlite3.Connection, number: int) -> dict:
    """One month of the plan, with each assignment's state and concepts."""
    snapshot_id = current_snapshot(conn)
    m = conn.execute(
        "SELECT * FROM plan_month WHERE snapshot_id = ? AND month = ?", (snapshot_id, number)
    ).fetchone()
    if m is None:
        raise PlanError(f"the plan has no month {number}")
    resources = []
    for r in conn.execute(
        "SELECT * FROM plan_resource WHERE snapshot_id = ? AND month = ? ORDER BY slot",
        (snapshot_id, number),
    ).fetchall():
        concepts = conn.execute(
            "SELECT c.id, c.name, c.tier,"
            " (SELECT count(*) FROM study_event s WHERE s.snapshot_id = c.snapshot_id"
            "  AND s.concept_id = c.id) AS events"
            " FROM plan_concept c WHERE c.snapshot_id = ? AND c.slot = ? ORDER BY c.position",
            (snapshot_id, r["slot"]),
        ).fetchall()
        links = conn.execute(
            "SELECT l.work_id, l.anchor_id, w.title FROM plan_link l"
            " JOIN work w ON w.id = l.work_id"
            " WHERE l.snapshot_id = ? AND l.slot = ?"
            " AND NOT EXISTS (SELECT 1 FROM deletion d"
            "                 WHERE d.target_kind = 'work' AND d.target_id = l.work_id)"
            " ORDER BY l.linked_at",
            (snapshot_id, r["slot"]),
        ).fetchall()
        resources.append(
            {
                **dict(r),
                "state": _state(links, concepts),
                "links": [dict(link) for link in links],
                "concepts": [dict(c) for c in concepts],
            }
        )
    return {**dict(m), "resources": resources}


def _state(links: list, concepts: list) -> str:
    if any(c["events"] for c in concepts):
        return "started"
    if links:
        return "linked"
    return "planned"


def progress(conn: sqlite3.Connection) -> list[dict]:
    """Per month: how many concepts by tier, and how many you have touched."""
    snapshot_id = current_snapshot(conn)
    rows = conn.execute(
        "SELECT m.month, m.title,"
        " count(c.id) AS concepts,"
        " sum(c.tier = 'master') AS master,"
        " sum(EXISTS (SELECT 1 FROM study_event s WHERE s.snapshot_id = c.snapshot_id"
        "             AND s.concept_id = c.id)) AS touched"
        " FROM plan_month m"
        " LEFT JOIN plan_resource r ON r.snapshot_id = m.snapshot_id AND r.month = m.month"
        " LEFT JOIN plan_concept c ON c.snapshot_id = r.snapshot_id AND c.slot = r.slot"
        " WHERE m.snapshot_id = ? GROUP BY m.month ORDER BY m.month",
        (snapshot_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def find_concepts(conn: sqlite3.Connection, text: str, limit: int = 20) -> list[dict]:
    """Concepts whose name contains ``text`` (case-insensitive), in plan order."""
    snapshot_id = current_snapshot(conn)
    rows = conn.execute(
        "SELECT c.id, c.name, c.tier, r.month, r.slot, r.label FROM plan_concept c"
        " JOIN plan_resource r ON r.snapshot_id = c.snapshot_id AND r.slot = c.slot"
        " WHERE c.snapshot_id = ? AND c.name LIKE ? ESCAPE '\\'"
        " ORDER BY r.month, c.slot, c.position LIMIT ?",
        (snapshot_id, "%" + _escape_like(text) + "%", limit),
    ).fetchall()
    return [dict(r) for r in rows]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
