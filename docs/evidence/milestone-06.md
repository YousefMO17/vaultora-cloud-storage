# Test evidence: milestone 06

Recorded on 2026-12-31. Identifiers and file contents are synthetic. The evidence of milestones [01](milestone-01.md), [02](milestone-02.md), [03](milestone-03.md), [04](milestone-04.md) and [05](milestone-05.md) describes those releases, and their journeys are still tested.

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

Local run: **392 passed in 268.41 seconds** (four parallel workers, each test file on its own disposable stack): 139 unit, 223 integration, 30 browser. The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push.

| File | Tests | What it proves |
|---|---|---|
| `tests/integration/test_conflicts.py` | 32 | When an upload is a conflict and when not, eight late edits at once, large uploads, every answer, refused answers, shared bytes |
| `tests/integration/test_device_conflicts.py` | 14 | Two devices: both edits survive, lost requests and answers, an edit between asking and sending, renamed files |
| `tests/e2e/test_conflicts_page.py` | 9 | Both sides and their differences, every button, an old view, content as text |
| `tests/unit/test_conflict_names.py` | 12 | Names of copies, reading a base |
| `tests/integration/test_device_sync.py` | 26 | Now also: nothing disappears that nobody has replaced, and the new commands |
| `tests/integration/test_migrations.py` | 7 | Now with migration 10 |
| Earlier files | 292 | The journeys of milestones 01 to 05 |

## No silent overwrite

`test_random_work_with_random_breaks_always_converges` lets two devices write, rename and delete files 25 times in a random order, with random broken connections. Milestone 05 required that every content which was on a disk when a sync finished is still in **some version**. A replaced text in the history passed that test.

This release requires more. The test writes down every content that a user replaced or deleted while it was in front of them. Everything else must still be **a file that both devices show**.

The normal run uses the random seeds 0 to 2. Seeds 0 to 79 were run once by hand: **80 passed**.

## Deliberate mistakes

Fourteen rules were removed from the code one at a time, in throw-away clones. Each time at least one test failed:

| Removed rule | Tests that failed |
|---|---|
| The server compares the base | 21 |
| A base names the file, not only a number | 1 |
| A base follows a renamed file | 1 |
| A large upload keeps its base until the end | 1 |
| An answer names the versions it compared | 3 |
| An answer is given under the owner's lock | 1 |
| A deletion names its version (server) | 1 |
| A deletion names its version (device) | 1 |
| A deletion names its version (page) | 1 |
| A copy of a copy moves up to the original | 1 |
| "Keep both" is announced in the change feed | 1 |
| A device keeps the old agreement when both sides changed | 10 |
| A renamed file does not swallow a new one | 1 |
| The page ignores the list of the previous folder | 1 |

The lock is tested with two answers at the same moment. Such a test can miss the mistake if one of them is much faster.

## What it costs

One run on 200,000 synthetic files in 100 folders. Medians are of 30 requests through HTTP.

| | Observed |
|---|---|
| Migration 10, including the start of the container | 1.3 seconds |
| Small upload without a base | 15.6 ms |
| Small upload of a new file with a base | 15.4 ms |
| Edit of the current version | 15.4 ms |
| Late edit, kept beside the original | 15.3 ms |
| List of 100 open conflicts | 10.9 ms |
| Answer: keep the original, the other, both | 7.7 ms, 9.3 ms, 7.6 ms |
| Objects in the store before and after 90 answers | 360 and 360 |
| A device sends 100 files that all changed on both sides, and receives the 100 others | 5.7 seconds |

The uploads differ by less than the variation between runs. The comparison costs nothing that can be seen here.

## Upgrading a copy of milestone 05

A lab of version 0.5 received a file with two versions, a file in the trash and an unfinished upload. Both volumes were copied while it was stopped, and version 0.6 started on the copy.

| Check | Observed |
|---|---|
| Migration | 10 ran by itself |
| Files, folders, versions | 7, 2 and 15 before and after |
| The unfinished upload | The missing part was sent to version 0.6 and the file completed with the right hash |
| The trash | Still held its file |
| A new device | Received everything |
| A new conflict on an upgraded file | Kept beside it and listed |
| The device program of version 0.5 | Could still receive and send. It names no base |
| `check --read` | 19 contents, 19 objects, no problem |

## Fresh installation

The repository was cloned from GitHub into an empty folder and started with the commands of the README, under its own project name and port. Two devices received a small file and a file of 33 MiB in five parts. Both then changed the small file. The second one reported the conflict, `conflicts` listed it, and `resolve --keep both` ended it. `compare` found no difference between the folders and `check --read` no problem in the stores. The project and its volumes were then removed.

## Memory

At the end of the measurements above: API 77 MiB, worker 69 MiB, RustFS 59 MiB, PostgreSQL 186 MiB.

## Not tested

- Two different computers. Both devices ran on the machine of the vault.
- More than 100 open conflicts, and conflicts between more than two devices in the random test. The server test uses eight.
- macOS, and network drives or cloud folders as a device folder.
- A sudden power loss of the machine.
- Firefox and Safari. Only Chromium browsers were used.
- A screen reader. The names of the buttons are tested, the experience is not.
