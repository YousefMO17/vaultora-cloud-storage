# Test evidence: milestone 04

Recorded on 2026-12-31. Identifiers and file contents are synthetic. The evidence of milestones [01](milestone-01.md), [02](milestone-02.md) and [03](milestone-03.md) describes those releases, and their journeys are still tested.

## Environment

| | |
|---|---|
| Machine | Windows 11, AMD Ryzen 7 260, 16 GB RAM |
| Docker | Engine 29.10.1, Compose 5.8.1, 8 GB available to containers |
| Database | PostgreSQL 18.7 with its default settings, limited to 512 MiB |
| Browser | Microsoft Edge, driven by Playwright 1.66.1 |
| CI | GitHub Actions, `ubuntu-24.04`, Google Chrome |

## Result

Local run: **252 passed in 213.04 seconds** (four parallel workers, each test file on its own disposable stack). The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push.

| File | Tests | What it proves |
|---|---|---|
| `tests/integration/test_versions.py` | 11 | The next version, restore, five writers at once, repeated completions, column rights |
| `tests/integration/test_trash.py` | 11 | The way back: moved folders, deleted trees, taken names, other owners |
| `tests/integration/test_retention.py` | 6 | What expires, what never does, shared bytes, locks, a store outage, large batches |
| `tests/integration/test_backup.py` | 3 | Restore into a new project, a damaged archive, an unfinished backup |
| `tests/e2e/test_versions_page.py` | 4 | The page: versions, trash, a taken name, the question before the end |
| `tests/integration/test_migrations.py` | 7 | Now also the jump from 0.3 with equal names |
| `tests/integration/test_consistency.py` | 7 | Now also bytes that changed without changing their size |
| Earlier files | 203 | The journeys of milestones 01 to 03 |

Earlier tests changed where the behaviour changed on purpose: the same upload twice is now one file with two versions, a full folder asks instead of refusing, and object keys are no longer the file's id. The test of the database role now checks that sizes, hashes and owners cannot be rewritten. It no longer checks that rows cannot be deleted, because retention needs that right.

## What versions cost when reading

One run on 200,000 synthetic files in 100 folders. The query was run once before measuring, so all blocks were in memory. It is the query of the API: one folder, newest first, 101 rows.

| | Milestone 03 | Milestone 04, one version per file | Three versions per file |
|---|---|---|---|
| Rows looked at | 101 | 101 files and 101 versions | the same |
| Blocks (8 KiB each) | 105 | 509 | 510 |
| Execution time | 0.082 ms | 1.184 ms | 2.074 ms |

The size and hash of a file now live in `versions`, and looking up each current version costs about four blocks. More versions do not make the list slower in a relevant way, because the lookup goes to one exact version. The two times of this release come from a single run each and vary. The blocks do not.

The simpler alternative keeps a copy of size and hash in `files`. It would save these lookups and add a second place that can be wrong. At about 1 ms per page that is not worth it yet.

## Upgrading

| Step | Observed |
|---|---|
| Migrations 5 to 7 on 200,000 rows | 4.7 seconds including the start of the container |
| Files with equal names in one folder | The newest kept its name, the older one became `notes (8413b4b6).txt` |

### Upgrading a copy of milestone 03

A lab of version 0.3 received four files, two of them with the same name, and an unfinished upload. Both volumes were copied while it was stopped, and version 0.4 started on the copy.

| Check | Observed |
|---|---|
| Migrations | 5, 6 and 7 ran by themselves |
| All four files | Downloaded with the SHA-256 recorded by version 0.3, each as version 1 |
| `check --read` | 4 contents, 4 objects, no problem |
| The unfinished upload | The missing part was sent to version 0.4 and the file completed with the right hash |
| The next upload of `notes.txt` | Version 2 |

## A restore writes a row and no object

```text
number |   object_key    | size_bytes |  sha256  | created  | replaced | restored_from 
--------+-----------------+------------+----------+----------+----------+---------------
      1 | files/0fe0d357… |         17 | 8a1cd505 | 14:19:41 | 14:19:42 |              
      2 | files/fa0b9616… |          4 | d13f2ead | 14:19:42 | 14:19:44 |              
      3 | files/0fe0d357… |         17 | 8a1cd505 | 14:19:44 |          |             1
(3 rows)
```

Versions 1 and 3 share one object. The store still held two objects after the restore.

## Retention

| Situation | Observed |
|---|---|
| A round with nothing to do, 200,000 files with 600,000 versions | 1.3 seconds including the start of the process |
| 5,000 expired versions with 5,000 object keys | 20.6 seconds in one round |
| A version whose bytes are used by a restored one | The row was removed, the object stayed |
| A file that is locked by somebody else | Skipped, removed in the next round |
| The object store is down | The rows go, the notes wait, the objects are deleted in a later round |

## Backup and drill

200 files of 1 MiB each, on the same disk:

| Step | Time |
|---|---|
| `backup` | 5.8 seconds, 210 MB |
| `drill`: new volumes, restore, start, read every byte, remove | 20 seconds |

The tests also change bytes inside a saved archive without changing its length. The drill then fails and names the object. A backup that is older than the retention was restored too, and its old versions and its trash were still there.

## Damage that the size cannot show

One byte of an object was replaced directly in the store.

```text
python -m app.check
contents in the database 3
objects in the store    3
missing objects         0
wrong size              0
orphaned objects        0
too recent to judge     0
exit code 0
```

```text
python -m app.check --read
contents in the database 3
objects in the store    3
missing objects         0
wrong size              0
damaged bytes           1
orphaned objects        0
too recent to judge     0
  damaged: files/21fb087b-41e9-4ccb-b4a9-a851762441b4
exit code 1
```

## Memory

Idle, right after the runs above on a small vault: API 77 MiB, worker 67 MiB, PostgreSQL 62 MiB, RustFS 49 MiB. During and shortly after the backup of 200 MiB, RustFS used 277 MiB of its 512.

## Not tested

- Firefox and Safari. Only Chromium browsers were used.
- A sudden power loss of the machine.
- A backup of more than 210 MB, and a restore on a second machine.
- Thirty real days. The tests set the times in the database back instead of waiting.
- More than five simultaneous uploads of the same name, because the API accepts five at a time.
