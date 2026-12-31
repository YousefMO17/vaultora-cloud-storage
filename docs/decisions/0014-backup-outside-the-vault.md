# 14. A backup is a folder outside the vault, and a drill proves it

Date: 2026-12-31. Status: accepted.

## Context

Versions and the trash live in the same database and the same disk as everything else. A lost volume, a wrong SQL statement or the end of retention takes them too.

## Options

1. **Copy the Docker volumes.** Complete, but both stores must stop, and the copy only fits the same product version.
2. **`pg_dump` and a tar archive written through the S3 interface.** Two ordinary files. The vault can keep working.
3. **Continuous archiving of PostgreSQL and a replicated bucket.** Loses almost nothing. Needs a second system to operate.

## Decision

Option 2, started by hand: `vaultora.ps1 backup <folder>`. Rows are saved first and bytes second. Objects are never overwritten and only the worker removes stored files, so the script stops the worker for that time. Every object the dump names is then still there.

`vaultora.ps1 drill <folder>` restores the backup into a new, disposable project, reads every byte, compares it with its hash and removes the project.

## Consequences

- Work done after the last backup is lost in a disaster. With one backup a day, that is up to a day. This is called the recovery point.
- A restore takes minutes, not seconds, and grows with the data. This is called the recovery time. The drill measures it.
- A restored copy keeps everything for ten years. With the normal retention, its worker would remove from an old backup exactly what somebody came back for.
- Unfinished uploads are not part of a backup. They are closed during a restore.
- The backup is not encrypted and not copied anywhere. On the same disk it does not survive the disk.
- Restoring one single file from a backup means restoring everything elsewhere and downloading it there.
