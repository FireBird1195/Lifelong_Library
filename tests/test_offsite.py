"""The off-site copy: restic encrypts the backup folder; drills and restores check it all.

Tests marked ``needs_restic`` run the real restic program against a repository in a
temporary folder. They are skipped where restic is not installed; CI installs it.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lifelong import anchors, journal
from lifelong import backup as backups
from lifelong import offsite as offsites
from lifelong.archive import Library
from lifelong.cli import app

QUOTE = "Use ROW_NUMBER() to assign one position to each row."
PASSWORD = "correct horse battery staple"
needs_restic = pytest.mark.skipif(shutil.which("restic") is None, reason="restic not installed")


@pytest.fixture(autouse=True)
def _no_outside_password(monkeypatch):
    for variable in offsites.PASSWORD_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def backed_up(lib, edition_a, tmp_path):
    """A library with a citation and a journal entry, backed up to a local folder."""
    a = lib.add_file(edition_a, label="A")
    anchor_id = anchors.pin(lib.conn, a.edition_id, 2, QUOTE)
    journal.think(lib.conn, "Tie breakers matter", links=[(anchor_id, "applies")])
    dest = tmp_path / "drive"
    backups.backup(lib.conn, lib.blobs, dest)
    return lib, dest


@pytest.fixture
def repo(tmp_path):
    restic = offsites.Restic(str(tmp_path / "offsite"), password=PASSWORD)
    offsites.init(restic)
    return restic


# ---- the round trip -----------------------------------------------------------------------


@needs_restic
def test_push_then_restore_brings_the_library_back(backed_up, repo, tmp_path):
    lib, dest = backed_up
    sent = offsites.push(repo, dest)
    assert sent["snapshot"] and sent["files_new"] > 0
    assert len(offsites.snapshots(repo)) == 1

    home = offsites.restore(repo, tmp_path / "new-laptop")
    with Library(home) as restored:
        assert [w["title"] for w in restored.works()] == [w["title"] for w in lib.works()]
        anchor_id = restored.conn.execute("SELECT id FROM anchor").fetchone()[0]
        assert anchors.resolve(restored.conn, anchor_id).status == "ok"


@needs_restic
def test_a_second_push_stores_only_what_changed(backed_up, repo):
    _, dest = backed_up
    offsites.push(repo, dest)
    again = offsites.push(repo, dest)
    assert again["files_new"] == 0 and again["bytes_added"] < 10_000
    assert len(offsites.snapshots(repo)) == 2


@needs_restic
def test_the_repository_holds_no_readable_text(backed_up, repo):
    _, dest = backed_up
    offsites.push(repo, dest)
    stored = b"".join(p.read_bytes() for p in Path(repo.repository).rglob("*") if p.is_file())
    assert b"ROW_NUMBER" not in stored and b"Tie breakers" not in stored
    assert b"SQLite format 3" not in stored


@needs_restic
def test_a_drill_checks_the_copy_end_to_end_and_is_logged(backed_up, repo, tmp_path):
    _, dest = backed_up
    offsites.push(repo, dest)
    log = tmp_path / "home" / "offsite-drills.jsonl"
    result = offsites.drill(repo, log=log)
    assert result["ok"], result["problems"]
    assert result["citations"] == {"ok": 1} and result["blobs_checked"] == 1
    assert json.loads(log.read_text().splitlines()[-1])["ok"] is True


@needs_restic
def test_a_damaged_repository_fails_its_drill(backed_up, repo):
    _, dest = backed_up
    offsites.push(repo, dest)
    data = sorted((Path(repo.repository) / "data").rglob("*"))
    pack = next(p for p in data if p.is_file())
    pack.chmod(0o600)  # restic stores its files read-only
    pack.write_bytes(b"\0" * pack.stat().st_size)
    result = offsites.drill(repo)
    assert not result["ok"] and result["problems"]


# ---- refusing with a reason -------------------------------------------------------------


@needs_restic
def test_the_wrong_password_is_named_plainly(backed_up, repo):
    _, dest = backed_up
    wrong = offsites.Restic(repo.repository, password="not it")
    with pytest.raises(offsites.OffsiteError, match="password is wrong"):
        offsites.push(wrong, dest)


@needs_restic
def test_a_repository_is_never_created_twice(repo):
    with pytest.raises(offsites.OffsiteError, match="already exists"):
        offsites.init(repo)


@needs_restic
def test_nothing_to_restore_or_push_is_said_plainly(repo, tmp_path):
    with pytest.raises(offsites.OffsiteError, match="no backups yet"):
        offsites.restore(repo, tmp_path / "new")
    with pytest.raises(offsites.OffsiteError, match="no complete backups"):
        offsites.push(repo, tmp_path / "empty-drive")


def test_restore_never_overwrites(tmp_path):
    target = tmp_path / "busy"
    target.mkdir()
    (target / "mine.txt").write_text("keep me")
    restic = offsites.Restic("unused", password=PASSWORD, binary="restic")
    with pytest.raises(offsites.OffsiteError, match="not empty"):
        offsites.restore(restic, target)


def test_without_restic_the_message_says_how_to_install_it(monkeypatch):
    monkeypatch.setattr(offsites.shutil, "which", lambda name: None)
    with pytest.raises(offsites.OffsiteError, match="winget install restic"):
        offsites.Restic("anywhere", password=PASSWORD)


# ---- the password -------------------------------------------------------------------------


def test_the_password_goes_in_the_environment_never_on_the_command_line(monkeypatch):
    seen = {}

    def fake_run(command, env, **kwargs):
        seen.update(command=command, env=env)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(offsites.subprocess, "run", fake_run)
    monkeypatch.setenv("RESTIC_PASSWORD_FILE", "/somewhere/else")
    offsites.Restic("repo", password=PASSWORD, binary="restic").run("snapshots")
    assert PASSWORD not in " ".join(seen["command"])
    assert seen["env"]["RESTIC_PASSWORD"] == PASSWORD
    assert "RESTIC_PASSWORD_FILE" not in seen["env"]  # ours wins, nothing is mixed
    assert seen["env"]["RESTIC_REPOSITORY"] == "repo"


def test_no_password_means_restic_is_not_run(monkeypatch):
    monkeypatch.setattr(offsites.subprocess, "run", lambda *a, **k: pytest.fail("ran restic"))
    with pytest.raises(offsites.OffsiteError, match="no password"):
        offsites.Restic("repo", binary="restic").run("snapshots")


def test_the_password_is_kept_in_the_credential_store(monkeypatch):
    keyring = pytest.importorskip("keyring")
    from keyring.backend import KeyringBackend

    class Memory(KeyringBackend):
        priority = 1
        store: dict = {}

        def get_password(self, service, username):
            return self.store.get((service, username))

        def set_password(self, service, username, password):
            self.store[(service, username)] = password

        def delete_password(self, service, username):
            self.store.pop((service, username), None)

    previous = keyring.get_keyring()
    keyring.set_keyring(Memory())
    try:
        assert offsites.stored_password("E:/Offsite") is None
        assert offsites.store_password("E:/Offsite", PASSWORD)
        assert offsites.stored_password("E:/Offsite") == PASSWORD
        assert offsites.stored_password("F:/Other") is None  # one password per repository
    finally:
        keyring.set_keyring(previous)


# ---- finding what restic restored ---------------------------------------------------------


def test_the_backup_folder_is_found_under_restics_full_path(backed_up, tmp_path):
    _, dest = backed_up
    nested = tmp_path / "restored" / "C" / "Users" / "me" / "drive"
    shutil.copytree(dest, nested)
    assert offsites.find_backup_folder(tmp_path / "restored") == nested


def test_a_restore_without_a_backup_folder_is_refused(tmp_path):
    (tmp_path / "restored" / "photos").mkdir(parents=True)
    with pytest.raises(offsites.OffsiteError, match="does not contain a backup folder"):
        offsites.find_backup_folder(tmp_path / "restored")


# ---- the commands -------------------------------------------------------------------------


@needs_restic
def test_the_commands_from_init_to_restore(backed_up, tmp_path, monkeypatch):
    _, dest = backed_up
    monkeypatch.setenv("LIFELONG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("RESTIC_PASSWORD", PASSWORD)
    repository = str(tmp_path / "cli-offsite")
    runner = CliRunner()

    out = runner.invoke(app, ["offsite", "init", repository])
    assert out.exit_code == 0, out.output
    assert "Write this password on paper" in out.output
    out = runner.invoke(app, ["offsite", "push", str(dest), repository])
    assert out.exit_code == 0 and "off-site snapshot" in out.output, out.output
    out = runner.invoke(app, ["offsite", "list", repository])
    assert out.exit_code == 0 and str(dest.resolve()) in out.output, out.output
    out = runner.invoke(app, ["offsite", "drill", repository])
    assert out.exit_code == 0 and "off-site drill passed" in out.output, out.output
    out = runner.invoke(app, ["offsite", "restore", repository, str(tmp_path / "back")])
    assert out.exit_code == 0 and "restored into" in out.output, out.output


def test_ci_runs_the_restic_tests():
    """The restic tests skip where restic is missing; in CI that would hide them."""
    if os.environ.get("CI") and shutil.which("restic") is None:
        pytest.fail("restic is not installed in CI, so the off-site tests were skipped")
