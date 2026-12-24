"""The off-site copy: your backup folder, encrypted with restic, somewhere else.

The local backup (``backup.py``) protects against a dead laptop. It does not protect
against a fire, a burglary or a flood that takes the laptop and the external drive
together. The third copy of the 3-2-1 rule lives somewhere else, and because it leaves
your hands, it must be encrypted with a key only you hold.

`restic <https://restic.net>`_ (BSD licence) does that part. It encrypts everything on your
computer before it is sent (AES-256, with a password only you know), stores each piece of
data once, and can write to a folder, an SFTP server, S3, Backblaze B2, or, through
rclone, Google Drive, OneDrive and about 70 other services. This module does not send
the live library: it sends the local backup folder, whose snapshots are already
consistent and complete-or-invisible, so restic never sees a half-written database.

Three commands, mirroring the local ones:

* ``push``: restic takes a snapshot of the backup folder into the repository.
* ``drill``: restic restores the newest snapshot into a temporary folder, and the local
  restore drill runs on what came back: integrity check, every file rehashed, every
  citation reopened. Restic's own ``check`` verifies the repository first.
* ``restore``: the day you need it, on a new computer: restic brings the backup folder
  back, and the local restore turns it into a library in a new folder.

The password is the one thing that cannot be recovered. It is kept in the system's
credential store (Windows Credential Manager, macOS Keychain) through ``keyring`` when that
is installed, passed to restic in its environment (never on the command line, where other
programs can read it), and never written to a file by this code.
"""

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import backup as backups
from .clock import utc_now

TAG = "lifelong-library"
KEYRING_SERVICE = "lifelong-library"
PASSWORD_VARIABLES = ("RESTIC_PASSWORD", "RESTIC_PASSWORD_FILE", "RESTIC_PASSWORD_COMMAND")
INSTALL_HINT = (
    "restic is not installed. Windows: winget install restic.restic"
    " (or scoop install restic). macOS: brew install restic. Linux: your package manager."
)
CHECK_SUBSET = "10%"  # a drill also reads and decrypts this share of the stored data


class OffsiteError(RuntimeError):
    """An off-site operation could not be completed; the message says why and what to do."""


def keyring_name(repository: str) -> str:
    return f"offsite:{repository}"


def stored_password(repository: str) -> str | None:
    """The repository's password from the credential store, if keyring is installed."""
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError:
        return None
    try:
        return keyring.get_password(KEYRING_SERVICE, keyring_name(repository))
    except KeyringError:
        return None


def store_password(repository: str, password: str) -> bool:
    """Keep the password in the credential store. False if there is no store to use."""
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError:
        return False
    try:
        keyring.set_password(KEYRING_SERVICE, keyring_name(repository), password)
    except KeyringError:
        return False
    return True


@dataclass
class Restic:
    """Runs restic for one repository. The password travels only in restic's environment."""

    repository: str
    password: str | None = None
    binary: str | None = None

    def __post_init__(self) -> None:
        self.binary = self.binary or shutil.which("restic")
        if self.binary is None:
            raise OffsiteError(INSTALL_HINT)

    def has_password(self) -> bool:
        return self.password is not None or any(os.environ.get(v) for v in PASSWORD_VARIABLES)

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["RESTIC_REPOSITORY"] = self.repository
        if self.password is not None:
            for variable in PASSWORD_VARIABLES:
                env.pop(variable, None)
            env["RESTIC_PASSWORD"] = self.password
        return env

    def run(self, *args: str, json_output: bool = False) -> str:
        if not self.has_password():
            raise OffsiteError("no password for the off-site repository")
        command = [self.binary, *args, *(["--json"] if json_output else [])]
        done = subprocess.run(
            command, env=self._env(), capture_output=True, text=True, encoding="utf-8"
        )
        if done.returncode != 0:
            raise OffsiteError(_explain(done.stderr or done.stdout, args[0]))
        return done.stdout


def _explain(stderr: str, action: str) -> str:
    text = " ".join(stderr.split())
    lowered = text.lower()
    if "wrong password" in lowered or "no key found" in lowered:
        return "the password is wrong for this off-site repository"
    if "repository does not exist" in lowered or "unable to open config file" in lowered:
        return "no off-site repository there yet; run: lib offsite init REPOSITORY"
    if "config file already exists" in lowered:
        return "an off-site repository already exists there"
    if "unable to create lock" in lowered or "repository is already locked" in lowered:
        return "the repository is locked by another restic run; wait for it, then try again"
    return f"restic {action} failed: {text[-500:]}"


def init(restic: Restic) -> None:
    """Create an empty, encrypted repository."""
    restic.run("init")


def push(restic: Restic, dest: Path) -> dict:
    """Send the local backup folder ``dest`` to the repository as a new restic snapshot."""
    dest = Path(dest).resolve()
    if not backups.snapshots(dest):
        raise OffsiteError(f"no complete backups in {dest}; run: lib backup {dest}")
    out = restic.run("backup", str(dest), "--tag", TAG, json_output=True)
    summary = {}
    for line in out.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get("message_type") == "summary":
            summary = message
    return {
        "snapshot": summary.get("snapshot_id", "")[:8],
        "files_new": summary.get("files_new", 0),
        "bytes_added": summary.get("data_added", 0),
        "bytes_total": summary.get("total_bytes_processed", 0),
    }


def snapshots(restic: Restic) -> list[dict]:
    """The repository's snapshots of a backup folder, oldest first."""
    out = restic.run("snapshots", "--tag", TAG, json_output=True)
    found = json.loads(out or "[]") or []
    return sorted(found, key=lambda s: s["time"])


def find_backup_folder(root: Path) -> Path:
    """Where a restored backup folder ended up. restic restores the full original path
    (``C/Users/you/Backup`` on Windows), so look for the folder that has snapshots."""
    for folder, dirs, _ in os.walk(root):
        path = Path(folder)
        if "snapshots" in dirs and "blobs" in dirs and backups.snapshots(path):
            return path
    raise OffsiteError("the off-site snapshot does not contain a backup folder")


def _restore_latest(restic: Restic, into: Path) -> Path:
    if not snapshots(restic):
        raise OffsiteError("the off-site repository has no backups yet; run: lib offsite push")
    restic.run("restore", "latest", "--tag", TAG, "--target", str(into))
    return find_backup_folder(into)


def drill(restic: Restic, log: Path | None = None) -> dict:
    """Practise a disaster: check the repository, bring the newest backup back into a
    temporary folder, and run the full local restore drill on it."""
    result = {"at": utc_now(), "repository": restic.repository, "ok": False, "problems": []}
    with tempfile.TemporaryDirectory(prefix="lifelong-offsite-", ignore_cleanup_errors=True) as t:
        try:
            restic.run("check", f"--read-data-subset={CHECK_SUBSET}")
            found = _restore_latest(restic, Path(t) / "restored")
            local = backups.drill(found)
            result.update(
                ok=local["ok"],
                problems=local["problems"],
                snapshot=local.get("snapshot"),
                citations=local.get("citations", {}),
                blobs_checked=local.get("blobs_checked", 0),
            )
        except (OffsiteError, backups.BackupError) as exc:
            result["problems"] = [str(exc)]
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(result, sort_keys=True) + "\n")
    return result


def restore(restic: Restic, target: Path) -> Path:
    """Rebuild a library in ``target`` (a new, empty folder) from the newest off-site copy."""
    target = Path(target)
    if target.exists() and any(target.iterdir()):
        raise OffsiteError(f"{target} is not empty; restore into a new folder")
    with tempfile.TemporaryDirectory(prefix="lifelong-offsite-", ignore_cleanup_errors=True) as t:
        found = _restore_latest(restic, Path(t) / "restored")
        try:
            return backups.restore(found, target)
        except backups.BackupError as exc:
            raise OffsiteError(str(exc)) from exc


def prune(restic: Restic, policy, log: Path | None = None) -> dict:
    """Forget the off-site snapshots ``policy`` (see retention.py) does not keep, and free
    their space, after an off-site drill passes. Returns what was kept and removed."""
    checked = drill(restic, log=log)
    if not checked["ok"]:
        problems = "; ".join(checked["problems"][:3])
        raise OffsiteError(f"the off-site drill failed, so nothing was deleted: {problems}")
    out = restic.run(
        "forget", "--tag", TAG, "--group-by", "", *policy.restic_args(), json_output=True
    )
    groups = json.loads(out or "[]") or []
    kept = [s["short_id"] for g in groups for s in g.get("keep") or []]
    removed = [s["short_id"] for g in groups for s in g.get("remove") or []]
    if removed:
        restic.run("prune")
    return {"kept": kept, "removed": removed, "drill": checked.get("snapshot")}
