"""Backup retention: keep 7 daily, 4 weekly, 12 monthly and one a year, delete the rest,
and never delete anything unless a restore drill passes first."""

import json
import os
import random
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lifelong import backup as backups
from lifelong import offsite as offsites
from lifelong import retention
from lifelong.archive import Library
from lifelong.cli import app

needs_restic = pytest.mark.skipif(shutil.which("restic") is None, reason="restic not installed")
PASSWORD = "correct horse battery staple"
START = datetime(2024, 1, 1, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _no_outside_password(monkeypatch):
    for variable in offsites.PASSWORD_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def every_day(days: int, start: datetime = START) -> dict[str, datetime]:
    return {f"s{i:04d}": start + timedelta(days=i) for i in range(days)}


# ---- the keep rule ----------------------------------------------------------------------------


def test_two_years_of_daily_backups_keep_about_two_dozen():
    times = every_day(730)
    kept = retention.choose(times, retention.Policy())
    # 7 days, then 4 weeks (the first is this week, already kept), 12 months, 2 years:
    # some snapshots are kept by more than one rule.
    assert 20 <= len(kept) <= 25
    newest = max(times, key=times.get)
    assert "newest" in kept[newest] and "daily" in kept[newest]
    assert "yearly" in kept[min(times, key=times.get)]  # the first backup, kept forever
    years = sorted(times[n] for n, why in kept.items() if "yearly" in why)
    assert [t.date().isoformat() for t in years] == ["2024-01-01", "2024-12-31", "2025-12-30"]


def test_the_newest_is_kept_even_by_an_empty_rule():
    kept = retention.choose(every_day(10), retention.Policy(0, 0, 0, 0))
    assert list(kept) == ["s0009"]


def test_several_backups_in_one_day_keep_that_days_newest_and_the_first():
    times = {f"t{h}": START + timedelta(hours=h) for h in range(5)}
    kept = retention.choose(times, retention.Policy(daily=7, weekly=0, monthly=0, yearly=0))
    assert sorted(kept) == ["t0", "t4"]  # the rule has room left, so the oldest stays too
    kept = retention.choose(times, retention.Policy(daily=1, weekly=0, monthly=0, yearly=0))
    assert sorted(kept) == ["t4"]


@needs_restic
def test_the_rule_is_the_same_as_restics(tmp_path):
    """Same snapshots, same policy: restic's own `forget` keeps exactly what we keep."""
    rng = random.Random(7)
    times = {}
    when = START
    for i in range(60):  # irregular: some days twice, gaps of up to three weeks
        when += timedelta(hours=rng.choice([3, 20, 26, 50, 24 * 9, 24 * 21]))
        times[f"n{i:02d}"] = when
    policy = retention.Policy(daily=5, weekly=3, monthly=6, yearly=1)
    env = {"RESTIC_PASSWORD": PASSWORD, "RESTIC_REPOSITORY": str(tmp_path / "repo")}
    run = lambda *a: subprocess.run(  # noqa: E731
        ["restic", *a], env={**os.environ, **env},
        check=True, capture_output=True, text=True,
    )  # fmt: skip
    run("init")
    data = tmp_path / "data"
    data.mkdir()
    ids = {}
    for name, at in times.items():
        (data / "x").write_text(name)
        out = run("backup", str(data), "--json", "--time", at.strftime("%Y-%m-%d %H:%M:%S"),
                  "--host", "h", "--tag", name)  # fmt: skip
        summary = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
        ids[summary[-1]["snapshot_id"][:8]] = name
    out = run("forget", "--dry-run", "--json", "--group-by", "", *policy.restic_args())
    theirs = {ids[s["short_id"]] for g in json.loads(out.stdout) for s in g["keep"]}
    assert set(retention.choose(times, policy)) == theirs


# ---- pruning a backup folder -----------------------------------------------------------------


@pytest.fixture
def folder(lib, edition_a, edition_b, tmp_path):
    """Six snapshots, one a month apart; edition B is deleted before the last three."""
    dest = tmp_path / "drive"
    b = lib.add_file(edition_b, label="B")
    lib.add_file(edition_a, label="A")
    made = []
    for i in range(6):
        if i == 3:
            lib.delete_work(b.work_id, reason="test")
        snap = backups.backup(lib.conn, lib.blobs, dest)
        manifest = json.loads((snap / "manifest.json").read_text())
        manifest["created_at"] = (START + timedelta(days=31 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        (snap / "manifest.json").write_text(json.dumps(manifest))
        made.append(snap.name)
    return dest, made, b.sha256


def test_pruning_keeps_the_rule_and_deletes_the_rest(folder):
    dest, made, b_sha = folder
    result = retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=2, yearly=0))
    assert result["drill"]["ok"]
    assert sorted(result["kept"]) == made[-2:]
    assert sorted(result["deleted"]) == made[:-2]
    assert [s.name for s in backups.snapshots(dest)] == made[-2:]
    for snap in backups.snapshots(dest):
        assert backups.verify_snapshot(dest, snap).ok


def test_a_file_no_snapshot_lists_is_cleared(folder):
    dest, made, _ = folder
    orphan = dest / "blobs" / "ab" / ("ab" + "0" * 62)  # e.g. copied by a crashed backup
    orphan.parent.mkdir(exist_ok=True)
    orphan.write_bytes(b"left over")
    staging = dest / "blobs" / "_staging"
    staging.mkdir(exist_ok=True)
    (staging / "tmp123").write_bytes(b"not a stored file")
    retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=3, yearly=0))
    assert not orphan.exists() and (staging / "tmp123").exists()
    assert json.loads((dest / "prunes.jsonl").read_text().splitlines()[-1])["blobs_deleted"] == 1


def test_a_file_a_kept_snapshot_needs_stays(folder):
    dest, made, b_sha = folder
    retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=6, yearly=0))
    assert backups.BlobStore(dest / "blobs").path_for(b_sha).exists()


def test_nothing_is_deleted_when_the_drill_fails(folder):
    dest, made, _ = folder
    newest = dest / "snapshots" / made[-1] / "archive.sqlite"
    newest.write_bytes(newest.read_bytes()[:-4096])  # damage the newest snapshot
    with pytest.raises(retention.RetentionError, match="drill failed"):
        retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=1, yearly=0))
    assert [s.name for s in backups.snapshots(dest)] == made


def test_a_backup_in_progress_stops_pruning_and_an_old_crashed_one_is_cleared(folder):
    import time

    dest, made, _ = folder
    running = dest / "snapshots" / ".partial-20990101T000000Z"
    running.mkdir()
    with pytest.raises(retention.RetentionError, match="may be running"):
        retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=1, yearly=0))
    day_ago = time.time() - 2 * 24 * 3600
    os.utime(running, (day_ago, day_ago))
    retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=1, yearly=0))
    assert not running.exists()


def test_the_restored_library_after_pruning_is_whole(folder, tmp_path):
    dest, made, _ = folder
    retention.prune(dest, retention.Policy(daily=1, weekly=0, monthly=1, yearly=0))
    home = backups.restore(dest, tmp_path / "restored")
    with Library(home) as restored:
        assert [w["title"] for w in restored.works()]  # edition A is there


def test_the_prune_command_shows_the_plan_and_asks(folder):
    dest, made, _ = folder
    runner = CliRunner()
    args = ["prune-backups", str(dest), "--daily", "1", "--weekly", "0", "--monthly", "2",
            "--yearly", "0"]  # fmt: skip
    shown = runner.invoke(app, [*args, "--dry-run"])
    assert shown.exit_code == 0 and shown.output.count("  delete  ") >= 4
    assert "nothing was deleted" in shown.output
    refused = runner.invoke(app, args, input="n\n")
    assert refused.exit_code == 1 and len(backups.snapshots(dest)) == 6
    done = runner.invoke(app, [*args, "--yes"])
    assert done.exit_code == 0, done.output
    assert "drill passed; deleted 4 snapshot(s)" in done.output
    assert len(backups.snapshots(dest)) == 2


def test_a_rule_that_keeps_nothing_is_refused(folder):
    dest, _, _ = folder
    out = CliRunner().invoke(
        app, ["prune-backups", str(dest), "--daily", "0", "--weekly", "0", "--monthly", "0",
              "--yearly", "0", "--yes"],
    )  # fmt: skip
    assert out.exit_code == 1 and "keep at least one more" in out.output


# ---- the off-site copy ------------------------------------------------------------------------


@needs_restic
def test_offsite_prune_forgets_what_the_rule_does_not_keep(folder, tmp_path):
    dest, _, _ = folder
    repo = offsites.Restic(str(tmp_path / "offsite"), password=PASSWORD)
    offsites.init(repo)
    for _ in range(4):  # four pushes today: today's newest, and the oldest (as restic does)
        offsites.push(repo, dest)
    result = offsites.prune(repo, retention.Policy(), log=tmp_path / "drills.jsonl")
    assert len(result["kept"]) == 2 and len(result["removed"]) == 2
    assert len(offsites.snapshots(repo)) == 2
    assert offsites.drill(repo)["ok"]


@needs_restic
def test_offsite_prune_deletes_nothing_if_the_drill_fails(folder, tmp_path, monkeypatch):
    dest, _, _ = folder
    repo = offsites.Restic(str(tmp_path / "offsite"), password=PASSWORD)
    offsites.init(repo)
    offsites.push(repo, dest)
    offsites.push(repo, dest)
    monkeypatch.setattr(offsites, "drill", lambda r, log=None: {"ok": False, "problems": ["x"]})
    with pytest.raises(offsites.OffsiteError, match="drill failed"):
        offsites.prune(repo, retention.Policy())
    assert len(offsites.snapshots(repo)) == 2


def test_policy_as_restic_arguments():
    assert retention.Policy(7, 4, 12, None).restic_args() == [
        "--keep-daily", "7", "--keep-weekly", "4", "--keep-monthly", "12",
        "--keep-yearly", "unlimited",
    ]  # fmt: skip
    assert "yearly" not in retention.Policy(1, 1, 1, 3).describe().split(", ")[3:]
    assert Path  # keeps the import used on every platform
