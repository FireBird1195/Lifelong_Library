# 06. Backups you can trust

## The idea

A lifelong library is only lifelong if it survives a dead laptop, a stolen bag, a bad
update and your own mistakes. The classic rule is **3-2-1**: three copies of your data, on
two different kinds of storage, with one copy somewhere else. For you that means:

1. the library on your laptop,
2. a backup on an external drive,
3. an encrypted copy off-site, made with restic (see "The off-site copy" below).

But copies alone are not enough. A backup fails in three quiet ways, and this code guards
against each one.

## Failure 1: copying a database while it is open

SQLite in WAL mode keeps recent changes in a separate `-wal` file. Copying
`archive.sqlite` with Explorer can capture the main file without the WAL, or half of a
write. The result looks fine and is missing your last hour, or is corrupt.

**Guard:** `backup.py` uses SQLite's own **online backup API** (`conn.backup(...)`), which
produces a consistent copy that includes the WAL, even while the library is open. The test
`test_backup_sees_uncommitted_wal_data` proves it.

## Failure 2: a backup that was only half written

A crash or an unplugged drive in the middle of a backup leaves an incomplete snapshot that
looks like a real one.

**Guard:** each snapshot is built in a `.partial-…` folder, its `manifest.json` (hashes
and record counts) is written last, and only then is the folder renamed to its real name.
Commands only see folders that have a manifest. A rename is atomic, so a snapshot is
either complete or invisible.

## Failure 3: a backup nobody has ever restored

Most people discover their backups do not work on the day they need them.

**Guard:** `lib drill DEST` restores the newest snapshot into a temporary folder, runs
SQLite's integrity check, rehashes every file, opens every citation, records the result in
`drills.jsonl`, and deletes the temporary copy. `lib backups DEST` shows when the last
drill passed.

## Files are stored once

Original files are named by hash in `DEST/blobs`, shared by every snapshot. A 900-page book
is copied once; later backups copy only new files. Each copy is rehashed on arrival.

## Deletions must stay deleted

You delete a book on Tuesday, then restore Monday's snapshot on Wednesday. Without care the
book comes back. **Guard:** every backup adds its deletion records to
`DEST/tombstones.jsonl` (never removing any), and every restore reapplies all of them.

## Restores never overwrite

`lib restore DEST NEWFOLDER` refuses a folder that has anything in it. You restore beside
your library, look at it with `LIFELONG_HOME` pointing there, and only then swap folders.
A restore that destroys the thing you were trying to save is a classic disaster.

## Commands

```powershell
uv run lib backup E:\LifelongBackup       # E: is your external drive
uv run lib drill E:\LifelongBackup        # practise restoring (do this monthly)
uv run lib backups E:\LifelongBackup      # list snapshots and the last drill
uv run lib verify-backup E:\LifelongBackup
uv run lib check                          # check the live library itself
```

## The off-site copy

A fire or a burglary can take the laptop and the external drive together. So the third
copy lives somewhere else, and because it leaves your hands, it is encrypted first.

**restic** does this (decision 0012). It is a separate program that encrypts everything
on your computer, with a password only you know, before anything is sent. What it sends
is your backup folder, whose snapshots are already complete and consistent. It stores
each piece once, so the second push sends only what changed.

```powershell
winget install restic.restic                            # once
uv sync --extra offsite                                 # keeps the password safe
uv run lib offsite init E:\Offsite                      # or sftp:, b2:, rclone:gdrive:...
uv run lib offsite push E:\LifelongBackup E:\Offsite    # after each lib backup
uv run lib offsite drill E:\Offsite                     # practise: monthly
uv run lib offsite restore E:\Offsite $HOME\LibraryBack # the day you need it
```

The **password** is the single point of failure. It is kept in Windows Credential
Manager, handed to restic privately, and never written to a file. Write it on paper too:
if it is lost, nobody can open the copy, which is exactly the point.

An off-site **drill** does three things: restic reads back and decrypts a tenth of the
stored data (a random tenth each time); the newest backup is restored into a temporary
folder; and the full local drill runs on what came back.

## Keeping backups from filling the disk

Every snapshot holds a whole copy of the database, so a backup a day for ten years is
3,650 copies. You do not need them all: last Tuesday's matters, but a Tuesday from 2029
does not when you have that month's last snapshot. **Retention** keeps recent backups
close together and older ones further apart (decision 0016):

| Rule | Keeps |
| --- | --- |
| 7 daily | the newest backup of each of the last 7 days that have one |
| 4 weekly | the newest of each of the last 4 weeks |
| 12 monthly | the newest of each of the last 12 months |
| one a year, forever | the newest of every year, and your very first backup |

```powershell
uv run lib prune-backups E:\LifelongBackup --dry-run   # show what would go
uv run lib prune-backups E:\LifelongBackup             # asks, drills, then deletes
uv run lib offsite prune E:\Offsite                    # the same rule off-site
```

Two safety rules: **nothing is deleted unless a restore drill of the newest backup
passes first** (pruning must never leave you with only backups that do not restore),
and a stored file is deleted only when no kept snapshot lists it. The off-site copy uses
restic's own `forget`, with the same rule; a test checks that both keep exactly the same
snapshots.


* **Where the backups go** (yours to decide; see the question in the thread). My
  recommendation: an external drive now, and an encrypted restic copy off-site.
  Do not point `lib backup` at a OneDrive or Google Drive folder yet: those copies are not
  encrypted with a key only you hold, and your library will hold private notes.
* **How often:** after every session of adding books or writing, plus a monthly drill.
  Automation (Windows Task Scheduler) comes once the habit is proven.

## Check yourself

1. Why can't you back up the library by copying `archive.sqlite` in Explorer?
2. The drive is unplugged halfway through `lib backup`. What do you find afterwards?
3. Why does restore refuse a folder that is not empty?
4. Why does the off-site copy send the backup folder rather than the live library?

<details><summary>Answers</summary>

1. With WAL mode, recent changes may be in `archive.sqlite-wal`, and a plain copy can catch
   a write halfway. The backup API makes a consistent copy that includes the WAL.
2. A `.partial-…` folder that every command ignores, and all earlier snapshots intact.
   The next backup works normally; files already copied are reused.
3. So a restore can never overwrite your current library or anything else. You restore
   beside it, check, then switch deliberately.
4. The backup folder's snapshots are already consistent and complete-or-invisible, so
   restic never copies a database halfway through a write. And one restore path then
   works for both copies, so it is the same code that every drill tests.
</details>
