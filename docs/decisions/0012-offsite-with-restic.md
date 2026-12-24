# 0012. The off-site copy: restic over the backup folder

## Context

Decision 0004 gave the library consistent local snapshots on an external drive, with
restore drills, and left the third copy of 3-2-1 for later: somewhere else, encrypted
with a key only you hold. The library holds bought books, private notes and decisions,
so a copy that a cloud provider (or anyone who gets into the account) can read is not
acceptable.

## Options

1. **Sync the backup folder to OneDrive or Google Drive as it is.** Easy, but readable by
   the provider and by anyone with the account. Rejected.
2. **Encrypt it ourselves** (for example, age or a zip with a password) and upload.
   Writing our own encryption and upload code is exactly the kind of code that fails
   silently. Rejected.
3. **restic** (BSD 2-clause): a separate, widely used backup program. Encrypts on your
   computer before anything leaves (AES-256 in counter mode with Poly1305 authentication,
   key derived from your password with scrypt), stores each piece of data once,
   compresses, checks its own repository, and writes to local folders, SFTP, S3,
   Backblaze B2, or through rclone to Google Drive, OneDrive and many others.
4. **Borg**: similar, but no native Windows build. Rejected for a Windows-first project.

## Decision

restic, run by `offsite.py` as a separate program (never imported or bundled; it is
installed with `winget install restic.restic`).

* **What is sent:** the local backup folder, not the live library. Its snapshots are
  already consistent and complete-or-invisible (0004), so restic never sees a database
  in the middle of a write, and one restore path (`backup.restore`) serves both copies.
* **The password** is kept in the system credential store through `keyring` (Windows
  Credential Manager), one entry per repository, and given to restic only in its
  environment, never on its command line where other programs can read it. restic's own
  `RESTIC_PASSWORD*` variables are respected for people who already use them. This code
  never writes the password to a file. `lib offsite init` tells you to write it on paper:
  a lost password cannot be recovered by anyone.
* **Drills:** `lib offsite drill` runs `restic check --read-data-subset=10%` (reads and
  decrypts a random tenth of the stored data each time, so a slowly failing disk or
  provider is caught without downloading everything), restores the newest snapshot into a temporary folder, and runs the full local
  drill on it: integrity check, every file rehashed, every citation reopened. Results go
  to `offsite-drills.jsonl` in the library folder.
* **Restores** go into a new, empty folder, as with local restores.
* **Tests** run the real restic against a repository in a temporary folder, on Linux and
  Windows in CI, including a damaged repository and a wrong password. They skip on a
  machine without restic, and a CI-only test fails if that skip would hide them.

## Consequences

* One more program to install, and one password that must not be lost.
* Where the copy lives (a second drive kept elsewhere, a server, B2, a cloud drive
  through rclone) is still your choice; the commands are the same for all of them.
* Retention (`restic forget --prune`) is not automated yet: every push is kept. It will
  come with the backup-retention work, with a drill before anything is deleted.

## Revisit if

restic stops being maintained, a provider you choose is not supported by restic or
rclone, or the library needs continuous (not session-by-session) off-site copies.
