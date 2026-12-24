"""Which backups to keep: a rule like "7 daily, 4 weekly, 12 monthly, one a year forever".

Every snapshot copies the whole database, so a backup folder grows by the size of the
database each time (``docs/limits.md``). Retention keeps recent snapshots close together
and older ones further apart, and deletes the rest:

* **daily 7**: the newest snapshot of each of the 7 most recent days that have one;
* **weekly 4**: the newest of each of the 4 most recent weeks (ISO weeks, Monday first);
* **monthly 12**: the newest of each of the 12 most recent months;
* **yearly**: the newest of each year, forever unless you give a number.

A snapshot kept by any rule stays. The newest snapshot always stays, and so does the
oldest while a rule has room left (with "one a year forever", that is always: your
first backup is kept). This is the rule restic uses for ``forget``, so the local folder
and the off-site copy follow the same policy (``lib prune-backups``, ``lib offsite
prune``).

Nothing is deleted unless a restore drill of the newest snapshot passes first: pruning
must never leave you with only backups that do not restore. Files (blobs) are shared by
snapshots, so a file is deleted only when no kept snapshot lists it.
"""

import json
import os
import shutil
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import backup as backups
from .clock import utc_now

PARTIAL_GRACE_S = 24 * 3600  # a .partial- snapshot younger than this may be a backup running


class RetentionError(RuntimeError):
    """Pruning was refused; the message says why. Nothing was deleted."""


@dataclass(frozen=True)
class Policy:
    daily: int = 7
    weekly: int = 4
    monthly: int = 12
    yearly: int | None = None  # None: one a year, forever

    def describe(self) -> str:
        yearly = "one a year forever" if self.yearly is None else f"{self.yearly} yearly"
        return f"{self.daily} daily, {self.weekly} weekly, {self.monthly} monthly, {yearly}"

    def restic_args(self) -> list[str]:
        yearly = "unlimited" if self.yearly is None else str(self.yearly)
        return [
            "--keep-daily", str(self.daily),
            "--keep-weekly", str(self.weekly),
            "--keep-monthly", str(self.monthly),
            "--keep-yearly", yearly,
        ]  # fmt: skip


def choose(times: dict[str, datetime], policy: Policy) -> dict[str, list[str]]:
    """{snapshot: the rules that keep it} for the snapshots to keep; the rest go."""
    rules = {
        "daily": (policy.daily, lambda t: t.date()),
        "weekly": (policy.weekly, lambda t: t.isocalendar()[:2]),
        "monthly": (policy.monthly, lambda t: (t.year, t.month)),
        "yearly": (policy.yearly, lambda t: t.year),
    }
    left = {name: count for name, (count, _) in rules.items()}
    last: dict[str, object] = {}
    kept: dict[str, list[str]] = {}
    newest_first = sorted(times, key=lambda n: (times[n], n), reverse=True)
    for i, name in enumerate(newest_first):
        when = times[name]
        if i == 0:
            kept.setdefault(name, []).append("newest")
        for rule, (_, bucket) in rules.items():
            if left[rule] is not None and left[rule] <= 0:
                continue
            key = bucket(when)
            # Like restic: the oldest snapshot is also kept while a rule has room left, so
            # the history reaches as far back as the rule allows.
            if last.get(rule) != key or i == len(newest_first) - 1:
                last[rule] = key
                kept.setdefault(name, []).append(rule)
                if left[rule] is not None:
                    left[rule] -= 1
    return kept


def _created(snapshot: Path) -> datetime:
    stamp = backups.read_manifest(snapshot)["created_at"]
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(UTC)


def _is_blob(path: Path) -> bool:
    """A stored file: named by its SHA-256, in the folder named by its first two digits."""
    name = path.name
    return (
        len(name) == 64
        and all(c in "0123456789abcdef" for c in name)
        and path.parent.name == name[:2]
    )


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def plan(dest: Path, policy: Policy) -> dict:
    """What pruning would keep and delete. Changes nothing."""
    dest = Path(dest)
    found = backups.snapshots(dest)
    if not found:
        raise RetentionError(f"no complete snapshots in {dest}")
    by_name = {s.name: s for s in found}
    kept = choose({s.name: _created(s) for s in found}, policy)
    keep_blobs = {sha for name in kept for sha in backups.read_manifest(by_name[name])["blobs"]}
    blob_root = dest / "blobs"
    stray = [
        f
        for f in (blob_root.glob("??/*") if blob_root.is_dir() else [])
        if f.is_file() and _is_blob(f) and f.name not in keep_blobs
    ]
    root = dest / "snapshots"
    partial = [p for p in root.iterdir() if p.name.startswith(".partial-")]
    leftover = [p for p in root.iterdir() if p.name.startswith(".deleting-")]
    return {
        "keep": {name: kept[name] for name in sorted(kept)},
        "delete": [s.name for s in found if s.name not in kept],
        "blobs": stray,
        "partial": partial,
        "leftover": leftover,
        "policy": policy,
    }


def prune(dest: Path, policy: Policy, *, drill: bool = True) -> dict:
    """Delete the snapshots (and files) the policy does not keep, after a passing drill."""
    dest = Path(dest)
    planned = plan(dest, policy)
    now = time.time()
    if young := [p.name for p in planned["partial"] if now - p.stat().st_mtime < PARTIAL_GRACE_S]:
        raise RetentionError(
            f"a backup may be running ({young[0]}); try again when it has finished"
        )
    result = {
        "at": utc_now(),
        "policy": policy.describe(),
        "kept": list(planned["keep"]),
        "deleted": [],
        "blobs_deleted": 0,
        "bytes_freed": 0,
    }
    if not any(planned[k] for k in ("delete", "blobs", "partial", "leftover")):
        return result
    if drill:
        checked = backups.drill(dest)
        result["drill"] = {"snapshot": checked.get("snapshot"), "ok": checked["ok"]}
        if not checked["ok"]:
            problems = "; ".join(checked["problems"][:3])
            raise RetentionError(f"the restore drill failed, so nothing was deleted: {problems}")
    root = dest / "snapshots"
    for name in planned["delete"]:
        folder = root / name
        result["bytes_freed"] += _size(folder)
        hidden = root / f".deleting-{name}"
        os.replace(folder, hidden)  # gone from every listing at once, then removed
        shutil.rmtree(hidden)
        result["deleted"].append(name)
    for crashed in planned["partial"] + planned["leftover"]:  # interrupted backups or prunes
        result["bytes_freed"] += _size(crashed)
        shutil.rmtree(crashed, ignore_errors=True)
    # Files only after the snapshots: a crash in between leaves extra files, never a
    # snapshot that lists a missing one. A backup that started meanwhile may be about to
    # list a file that looks unused, so then the files wait for the next prune.
    if any(p.name.startswith(".partial-") for p in root.iterdir()):
        planned["blobs"] = []
    for blob in planned["blobs"]:
        result["bytes_freed"] += blob.stat().st_size
        blob.unlink()
        result["blobs_deleted"] += 1
    with (dest / "prunes.jsonl").open("a", encoding="utf-8", newline="\n") as log:
        log.write(json.dumps(result, sort_keys=True) + "\n")
    return result
