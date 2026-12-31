# Test evidence: milestone 03

Recorded on 2026-12-31. Identifiers and file contents are synthetic. The evidence of [milestone 01](milestone-01.md) and [milestone 02](milestone-02.md) describes those releases, and their tests still run.

## Environment

| | |
|---|---|
| Machine | Windows 11, AMD Ryzen 7 260, 16 GB RAM |
| Docker | Engine 29.10.1, Compose 5.8.1, 8 GB available to containers |
| Database | PostgreSQL 18.7 with its default settings, limited to 512 MiB |
| Browser | Microsoft Edge, driven by Playwright 1.66.1 |
| CI | GitHub Actions, `ubuntu-24.04`, Google Chrome |

## Result

Local run: **215 passed in LOCALTIME seconds** (four parallel workers, each test file on its own disposable stack). The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push.

| File | Tests | What it proves |
|---|---|---|
| `tests/unit/test_cursors.py` | 24 | Page borders, damaged cursors, folder names |
| `tests/unit/test_check.py` | 9 | Every way the two stores can disagree, and files that arrive during the check |
| `tests/unit/test_migrate.py` | 6 | Order, gaps, edited files, a database newer than the code |
| `tests/integration/test_owners.py` | 16 | Ten requests with a known id of somebody else, the composite foreign key, column rights |
| `tests/integration/test_folders.py` | 15 | Moves, loops, opposite moves at the same time, deletion during an upload |
| `tests/integration/test_paging.py` | 10 | Every file exactly once, files added while paging, the query plans of a folder and of the top level |
| `tests/integration/test_migrations.py` | 6 | Upgrades from 0.1 and 0.2, a failing migration, a refused start |
| `tests/integration/test_consistency.py` | 6 | Lost, cut and orphaned objects, a database killed between bytes and row |
| `tests/e2e/test_folders_page.py` | 6 | The page: folders, dialogs, "Show more", owners |
| Earlier files | 117 | The journeys of milestones 01 and 02 |

Two earlier tests changed. The database outage test now expects that nothing is stored ([journal 13](../engineering-journal.md)), and the phone test checks that every action is reachable without scrolling sideways, because rows now have four actions.

## The listing query before and after its index

One run on 200,000 synthetic rows in 100 folders. The query was run once before measuring, so all blocks were already in memory. It is the query of the API: one folder, newest first, 101 rows.

| | Without the index | With the index |
|---|---|---|
| Plan | Parallel Seq Scan with two extra workers, then Sort | Index Scan, no Sort |
| Rows looked at | about 200,000 | 101 |
| Blocks read (8 KiB each) | 5,092 | 105 |
| Execution time | 12.272 ms | 0.082 ms |

```text
Limit (actual time=9.113..12.249 rows=101.00 loops=1)
  Buffers: shared hit=5092
  ->  Gather Merge
        Workers Launched: 2
        ->  Sort  (Sort Method: top-N heapsort  Memory: 77kB)
              ->  Parallel Seq Scan on files (actual rows=666.67 loops=3)
                    Rows Removed by Filter: 66001
```

```text
Limit (actual time=0.011..0.070 rows=101.00 loops=1)
  Buffers: shared hit=105
  ->  Index Scan using files_newest_in_folder on files (actual rows=101.00 loops=1)
        Index Cond: ((owner_id = '…0001'::uuid) AND (folder_id = '6c664eee-…'::uuid))
```

Both plans are shortened. The cost of the index: 15 MB next to a table of 39 MB, 122 ms to build, and one more structure to update for every new or moved file.

| Page 19 of the same folder | Rows looked at | Blocks | Time |
|---|---|---|---|
| `OFFSET 1800` | 1,901 | 1,922 | 1.495 ms |
| Cursor | 101 | 105 | 0.100 ms |

The top level is stored as `NULL`, and there the index alone was not enough ([journal 14](../engineering-journal.md)). Measured the same way, with 200,000 files and 20,000 folders at the top level:

| First page of the top level | Blocks | Time |
|---|---|---|
| Files, `ORDER BY created_at DESC, id DESC` | 4,970 | 20.666 ms |
| Files, `ORDER BY folder_id, created_at DESC, id DESC` | 9 | 0.059 ms |
| Folders, `ORDER BY name` | 187 | 3.789 ms |
| Folders, `ORDER BY parent_id, name` | 3 | 0.048 ms |

These rows were inserted in time order, so neighbours in the list are also neighbours on disk. That is why 101 rows need 9 blocks here and 105 above.

For a few thousand files nobody would notice the difference. The numbers show how the work grows. They are not a performance promise. A test asserts the plan and the number of rows, never the time.

## Upgrading a copy of milestone 02

Both volumes of a stopped milestone 02 lab (four files of 33 MiB and two unfinished uploads) were copied into a new project.

| Step | Observed |
|---|---|
| Plain start of 0.3 on the old tables | `migrate` ended with code 1: `This database has tables but no history…`. The API was not started and nothing was changed |
| `--adopt 2` | Migrations 1 and 2 recorded, 3 and 4 applied |
| Start | All services healthy |
| Consistency check | 4 files, 4 objects, no problem |
| Download of all four files | SHA-256 equal to the recorded one |
| Unfinished uploads | Both still there, with 2 of 5 parts each |
| The original lab | Not touched, the volumes were mounted read-only |

## Moving a file

The row of `notes.txt` before and after a move. Only the folder differs.

```text
before  notes.txt | folder b5b22002 | files/b35e1286-d702-4ef3-894b-37a33d978f3d | 13 | 244fe744bc5a
after   notes.txt | folder 4411b17a | files/b35e1286-d702-4ef3-894b-37a33d978f3d | 13 | 244fe744bc5a
```

## Damage on purpose

One object was deleted and one unknown object was added, both directly in the store.

```text
files in the database   2
objects in the store    2
missing objects         1
wrong size              0
orphaned objects        1
too recent to judge     0
  missing: files/b10aa221-2561-4900-bf70-0bf29a730c78
  orphans: files/orphan
```

Without `--older-than 0`, the new orphan was counted as "too recent to judge" and left alone. With `--remove-orphans` it was deleted. After the lost object was put back, the check ended with exit code 0. The missing file itself cannot be repaired by the check: that needs a backup.

With 200,000 rows that had no object at all, the check took 1.9 seconds and its process used up to 146 MiB.

## A fresh clone

The repository was cloned from GitHub into an empty folder, and the steps of the README were followed.

| Step | Observed |
|---|---|
| `init`, then `start` | All services healthy 10 seconds after `start`. The base images were already on the machine |
| Folder and upload | `School`, then `notes.txt` inside it with the expected SHA-256 |
| `migrations` | Four migrations applied |
| `check` | 1 file, 1 object, no problem, exit code 0 |
| `down`, then `start` | The file is still in its folder |
| `test` | The 215 tests above |

## Demo recording

[`vaultora-03-demo.mp4`](../media/vaultora-03-demo.mp4) records the real page in real time. The captions were added afterwards.

## Not covered

- A real sign-in. The owner is a label, and nothing here is a security boundary against a person who can reach the page.
- Several people changing the same tree for a long time. Only pairs and small groups of simultaneous requests were tested.
- Deep trees. The deepest path in the tests has two levels, and nothing limits the depth.
- Migrations that must not block a very large table.
- A migration that is interrupted by a power loss. The tested failure is an SQL error in the middle.
- Firefox and Safari.
