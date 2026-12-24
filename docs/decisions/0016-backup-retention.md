# 0016. Backup retention

## Context

Each local snapshot copies the whole database (`docs/limits.md`: at 2.4 GB of database,
each snapshot is 2.4 GB), and every off-site push is kept (decision 0012 left retention
for later). Over a lifetime that fills any disk. Deleting backups is the one step in this
project that destroys data on purpose, so it has to be the most careful.

## Options

1. **Keep everything.** Simple and safe until the disk is full; then the newest backup
   fails, which is the worst way to find out.
2. **Keep the last N.** Easy, but N daily backups cover only N days of history.
3. **Grandfather-father-son: N daily, N weekly, N monthly, N yearly.** Recent history is
   dense, old history sparse, and the total stays small (about two dozen snapshots after
   two years). It is what restic's `forget` does. Chosen.

## Decision

* `retention.choose` implements restic's rule exactly, including its detail that the
  oldest snapshot is kept while a rule has room left. A test makes 60 snapshots at
  irregular times in a real restic repository and checks that restic's `forget` keeps
  the same set.
* Default: 7 daily, 4 weekly, 12 monthly, one a year forever. Every number can be
  changed; a rule that would keep only the newest snapshot is refused.
* `lib prune-backups DEST` shows the plan and asks (`--dry-run` to only show, `--yes` for
  scripts). Then it runs a restore drill of the newest snapshot; if that fails, nothing
  is deleted. Snapshots are renamed out of sight before removal, and files are deleted
  only after the snapshots, and only those no kept snapshot lists, so a crash part way
  leaves extra files, never a snapshot missing one. A `.partial-` snapshot under a day old
  (a backup may be running) stops the prune; older ones are interrupted backups and are
  cleared. Each prune is logged in `prunes.jsonl` beside `drills.jsonl`.
* `lib offsite prune REPOSITORY` runs an off-site drill first, then
  `restic forget --tag lifelong-library --group-by ''` with the same rule, then
  `restic prune`.

## Consequences

* Two years of daily backups become about two dozen snapshots instead of 730.
* A deleted book stays in the backups as long as any kept snapshot lists it: deletions
  are records (decision 0004), so its file goes only when the last snapshot that had it
  is pruned.
* Pruning is still a command you run. Scheduling it, with backups, comes with the
  automation step.

## Revisit if

Snapshots stop copying the whole database (incremental backups), which would change
what each one costs; or a law or a person needs a deleted file gone from every backup at
once.
