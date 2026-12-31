# Test evidence: milestone 05

Recorded on 2026-12-31. Identifiers and file contents are synthetic. The evidence of milestones [01](milestone-01.md), [02](milestone-02.md), [03](milestone-03.md) and [04](milestone-04.md) describes those releases, and their journeys are still tested.

## Environment

| | |
|---|---|
| Machine | Windows 11, AMD Ryzen 7 260, 16 GB RAM |
| Docker | Engine 29.10.1, Compose 5.8.1, 8 GB available to containers |
| Database | PostgreSQL 18.7 with its default settings, limited to 512 MiB |
| Devices | Python 3.12.10 on the host, two folders on the same disk |
| Browser | Microsoft Edge, driven by Playwright 1.66.1 |
| CI | GitHub Actions, `ubuntu-24.04`, Google Chrome |

## Result

Local run: **326 passed in 244.34 seconds** (four parallel workers, each test file on its own disposable stack): 127 unit, 178 integration, 21 browser. The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push.

| File | Tests | What it proves |
|---|---|---|
| `tests/integration/test_changes.py` | 19 | Every kind of change is reported once, in order, never ahead of an unfinished one. Repeated uploads |
| `tests/integration/test_device_sync.py` | 27 | Two devices: every action, lost requests and answers, a stopped server, both sides changed, random work |
| `tests/unit/test_device.py` | 26 | Names, paths, state after a crash, the cost of a quiet round |
| `tests/e2e/test_live_page.py` | 2 | The page notices a change and does not disturb an open dialog |
| `tests/integration/test_backup.py` | 3 | Now also: an old cursor is refused by a restored vault |
| `tests/integration/test_migrations.py` | 7 | Now with migrations 8 and 9 |
| Earlier files | 242 | The journeys of milestones 01 to 04 |

## Convergence

`test_random_work_with_random_breaks_always_converges` lets two devices write, rename and delete files and folders 25 times in a random order. About six of ten steps are followed by a sync in which one randomly chosen kind of call is set to fail, before it arrives or after it was done. If that breaks the sync, the program is restarted from `state.db`. Afterwards the test requires that

- both folders have the same tree and the same bytes,
- the vault shows exactly the same,
- every content that was on a disk when a sync finished is still in some version,
- the consistency check finds no missing and no orphaned object.

The normal run uses the random seeds 0 to 2. Seeds 0 to 59 were run once by hand while the engine was being written, before the third rule above was part of the test. Seeds 0 to 29 were run again with the engine of this release and all four rules. All converged.

## Deliberate mistakes

Twelve rules were removed from the code one at a time, in throw-away clones, to see whether a test notices. Ten were noticed at once. Two were not:

| Removed rule | First result | Now |
|---|---|---|
| Delete only a version that this device has held | not noticed | `test_a_deletion_waits_until_the_newer_version_was_seen` |
| Use the same operation id for a repetition | not noticed | `test_a_request_that_arrives_late_and_its_repetition_are_one` |

One of the ten closes a gap from milestone 04: nobody noticed when `trash.put_file` ran without the owner's lock.

## What the change feed costs

One run on 200,000 synthetic files in 100 folders. Medians are of 30 requests through HTTP.

| | Observed |
|---|---|
| Migrations 8 and 9, including the start of the container | 2.7 seconds |
| Size of `changes` with its indexes | 30 MB for 200,100 rows |
| Query for the last 50 changes | 8 blocks, 0.09 ms |
| "Is there anything new?", nothing new | 6.2 ms |
| A page of 200 changes | 10.3 ms |
| The whole feed, as a new device reads it | 200,130 items, 1,001 requests, 13.2 seconds |
| Small upload with the triggers | 15.3 ms |
| Small upload with the triggers switched off | 14.9 ms |

The difference between the last two is smaller than the variation between runs.

## What a device costs

500 files of 1,000 bytes in ten folders:

| | Observed |
|---|---|
| First device sends all | 17.9 seconds |
| Second device receives all | 8.7 seconds |
| A round with nothing to do | 172 ms, and 1,312 ms before the fix in [journal entry 19](../engineering-journal.md) |
| One changed file | 328 ms, two rounds |

Files are sent one after another. That is simple and slow. Another test run was using the machine during this measurement.

## Upgrading a copy of milestone 04

A lab of version 0.4 received a file with two versions, a file in the trash and an unfinished upload. Both volumes were copied while it was stopped, and version 0.5 started on the copy.

| Check | Observed |
|---|---|
| Migrations | 8 and 9 ran by themselves |
| Files, folders, versions | 2, 1 and 4 before and after |
| The change feed | 2 files and 1 folder |
| The unfinished upload | The missing part was sent to version 0.5 and the file completed with the right hash |
| The trash | Still held its file |
| A new device | Received everything |
| `check --read` | 5 contents, 5 objects, no problem |

## Fresh installation

The repository was cloned from GitHub into an empty folder and started with the commands of the README, under its own project name and port. One device sent a small file and a file of 33 MiB in five parts, a second device received both, and `compare` found no difference. The project and its volumes were then removed.

## Memory

During the measurements above: API 75 MiB, worker 67 MiB, RustFS 59 MiB, PostgreSQL 190 MiB. The database had just handled 200,000 synthetic rows.

## Not tested

- Two different computers. Both devices ran on the machine of the vault.
- macOS, and network drives or cloud folders as a device folder.
- A sudden power loss of the machine.
- Firefox and Safari. Only Chromium browsers were used.
- A device folder with more than 500 files.
- Files over 33 MiB sent by a device.
