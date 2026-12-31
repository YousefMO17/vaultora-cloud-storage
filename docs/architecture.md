# Architecture and guarantees

This page describes milestone 06 as implemented.

## Parts

| Service | Process | Image | Internal port | Host port | Stored state | Health signal |
|---|---|---|---|---|---|---|
| `api` | uvicorn running FastAPI | built from `services/api` | 8000 | `127.0.0.1:8086` | none | `/health/ready` |
| `worker` | `python -m app.worker` | the same image | none | none | none | a cleanup round succeeded in the last three minutes |
| `migrate` | `python -m app.migrate`, then it exits | the same image | none | none | none | exit code 0 |
| `db` | PostgreSQL 18.7 | `postgres:18.7-trixie` | 5432 | none | volume `db-data` | `pg_isready` over TCP |
| `objects` | RustFS 1.1.0 | `rustfs/rustfs:1.1.0` | 9000 | none | volume `object-data` | `/health/ready` |

![Runtime](images/runtime.svg)

The API joins two networks. `edge` lets Docker publish its port. `backend` is internal: `db`, `objects`, `worker` and `migrate` have no published port and no route to the internet.

## Where things live

![Data model](images/data-model.svg)

PostgreSQL knows names, folders, owners, versions, sizes and hashes. The object store knows only `files/<random id>` and bytes. Every upload gets a key of its own, and an object is never overwritten. Renaming, moving and restoring change rows and never an object.

![Moving a file](images/move-file.svg)

Every query asks for the owner as well as the id. The owner comes from a cookie that anyone can write, so this separates data and does not protect it. See [decision 9](decisions/0009-owner-label-before-sign-in.md).

## Changes and devices

![Change feed](images/change-feed.svg)

Every change of a file or a folder gets the owner's next number, in the same transaction. `GET /api/changes?cursor=` returns what has a higher number than the client has seen. Numbers become visible in their order, so a client cannot skip one. See decisions [15](decisions/0015-one-number-for-every-change.md) and [16](decisions/0016-latest-state-not-a-log.md).

![One round of a device](images/sync-round.svg)

`device/` is a simulated device: a program outside of Docker that keeps one folder equal to the vault. It compares three descriptions of the same files. See [decision 18](decisions/0018-a-device-remembers-the-agreement.md).

![Three descriptions](images/three-states.svg)

| File | Knows about |
|---|---|
| `device/api.py` | HTTP. Separates "no answer" from "a clear no" |
| `device/state.py` | `state.db`: the server's list, the agreements, the cursor, an unanswered upload |
| `device/disk.py` | The folder: scanning, hashing, replacing without losing work |
| `device/engine.py` | The five steps of a round |
| `device/__main__.py` | The command line, waiting and trying again |

The web page keeps no copy. It asks every three seconds whether anything has changed and then draws the list again.

## Conflicts

![A conflict](images/conflict.svg)

Every upload of the page and of a device names the version it was made from. If that is not the current one any more, somebody else was faster, and the bytes are stored beside the original as `name (conflict from device).ending`. A row in `conflicts` connects the two. See decisions [19](decisions/0019-an-edit-names-its-base.md) and [20](decisions/0020-a-late-edit-becomes-a-second-file.md).

![The comparison](images/base-check.svg)

| Case | Result |
|---|---|
| Both changed the same version | Two files, one open conflict |
| Both added a file with the same name | The same |
| Both made the same change | No conflict |
| Renamed here, edited there | The edit follows the file to its new name |
| Deleted here, edited there | The edit wins and the file comes back |
| A renamed file meets a new one with that name | Two files, one open conflict. Neither becomes a version of the other |

A conflict ends only with an answer: keep the original, keep the other one, or keep both. The answer names the two versions that were compared, and is refused if either has changed since. See [decision 21](decisions/0021-a-decision-names-what-it-compared.md).

![The three answers](images/conflict-decisions.svg)

## Versions

![Three versions, two objects](images/versions.svg)

The name and the folder decide. The same name in the same folder is the next version, everywhere else it is another file. Uploads of one name at the same moment queue up on the owner's lock, so each gets its own number. See [decision 11](decisions/0011-versions-are-rows.md).

## The trash and the end of a file

![From listed to gone](images/file-life.svg)

Deleting sets a time and removes the file from its folder. See [decision 12](decisions/0012-delete-in-two-steps.md).

![Retention](images/retention.svg)

The worker removes versions that were replaced more than 30 days ago and files that were deleted more than 30 days ago. `VERSION_KEEP_SECONDS` and `TRASH_KEEP_SECONDS` change that. See [decision 13](decisions/0013-retention-in-the-worker.md).

## Versions are not a backup

![What each one can undo](images/versioning-or-backup.svg)

A backup is made and tested on request:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 backup backups\monday
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 drill backups\monday
```

![Saving a backup](images/backup.svg)

The drill restores into a new Compose project with its own volumes, reads every byte and removes that project again. To keep a restored copy and look around in it, use `python scripts/backup.py restore FOLDER --project NAME --port PORT`. See [decision 14](decisions/0014-backup-outside-the-vault.md).

## Changing the schema

![Migrations](images/migrations.svg)

The tables come from `services/api/migrations`. The `migrate` container runs what is missing before the API may start, and it is the only one of our containers that knows the admin password. See [decision 7](decisions/0007-numbered-migrations.md) and [upgrading](upgrading.md).

## Long lists

`GET /api/files` and `GET /api/folders` return at most 200 items. If there are more, `X-Next-Cursor` holds the value for the next request. See [decision 10](decisions/0010-cursor-pages.md).

![One index range instead of the whole table](images/index-range.svg)

## Comparing the two stores

![Consistency check](images/consistency.svg)

`vaultora.ps1 check` reports and changes nothing. Orphans are removed only on request:

```powershell
docker compose exec worker python -m app.check --remove-orphans
```

Directly before each deletion the database is asked once more. Objects younger than an hour are never treated as orphans. With `--read` the check also reads every object and compares its SHA-256.

## Two ways to upload

| | Up to 8 MiB in the page | Larger files |
|---|---|---|
| Requests | One `POST /api/files` | One start, one `PUT` per part, one completion |
| Bytes wait in | `/tmp` of the container | Memory, one part per request |
| Interrupted | Starts again | Continues with the missing parts |
| Described in | [milestone 01](images/upload-success.svg) | this page |

The API itself accepts up to 10 MiB in one request and up to 2 GiB in parts.

## A large upload

![Upload in parts](images/upload-parts.svg)

1. **Start.** The API opens a multipart upload in the object store, then records it. The part size is stored with the upload, so changing the setting later does not break uploads in progress.
2. **Parts.** The state, the part number and the exact length are checked before the body is read. The body must match its SHA-256. The bytes are stored first and the row second, the same order as in [decision 2](decisions/0002-write-order.md).
3. **Completion.** The upload moves to `completing`, which refuses new parts and cancellation. The store joins the parts. The API reads the whole object back and compares every part's hash with the recorded one. One database transaction then adds the file and closes the upload.

![Upload states](images/upload-states.svg)

## What survives an interruption

![Resume](images/upload-resume.svg)

| Interruption | Result |
|---|---|
| Connection lost inside a part | That part is not recorded. The client sends it again |
| API killed between parts | Recorded parts stay. The client continues |
| API killed after the bytes of a part, before its row | The part is sent again and replaces the copy |
| API killed during completion | The client may repeat the completion. If it never does, the worker finishes it after five minutes |
| Reply of the completion lost | Repeating it returns the same file |
| Object store down | `503`. Stored parts are kept |
| Answer of a small upload lost | The device asks for the result by its number, or sends the same request again. One version |
| Device stopped in the middle of a round | Every finished step is in `state.db`. The next round continues |
| Device offline for a long time | It reads each changed item once, in its state of now |
| Vault restored from a backup | Old cursors get `410`. Devices compare everything again |
| Nobody returns | The upload expires after 24 hours and the worker removes its parts |

## Guaranteed

- A listed file had its bytes accepted by the object store before it was listed. A large file was also read back and matched.
- An object is never overwritten. A new upload, a restore or a rename cannot damage an older version.
- A client that follows the cursor sees every change, in order. A change that is still being written cannot be skipped.
- An upload that names its base never replaces a version that its sender has not seen. Neither does a deletion that names a version, nor the answer to a conflict.
- Both halves of a conflict stay ordinary files until somebody decides. Every answer leaves both contents reachable for 30 days.
- An upload with an `Idempotency-Key` becomes at most one version within 30 days.
- Devices that keep syncing end with the same folders, the same files and the same bytes. This was tested with random work and random breaks.
- A device replaces or removes a file only if it still has the content that the device has seen there.
- Uploads of the same name at the same moment all stay in the history, each with its own number.
- A restore never removes a version. It adds one.
- Bytes are deleted only after the last row that needs them is gone, and a crash cannot forget them.
- Repeating a part, a completion or a cancellation gives the same result as doing it once.
- One upload becomes at most one version, even when several completions run at the same time.
- A request holds at most one part in memory, and at most five uploads or parts are received at once. A silent sender gives its place back after 60 seconds.
- The API's database role can rename and move a finished file. It can delete it, which retention needs. It cannot change its owner, or the size, hash and key of any version.
- A folder and everything in it belong to the same owner. The database enforces this.
- Folders form a tree. No sequence of moves creates a loop, even when two requests arrive together.
- Walking through the pages returns every file that existed at the start exactly once.

## Not guaranteed

- **An upload without a base still replaces without a warning**, for clients of earlier milestones. The replaced version stays in the history.
- **Nothing is merged.** The page marks different lines of small text files. A person combines them.
- **Names are not compared.** Two devices that rename one file to different names end with the later name.
- **Restoring an old version does not check for a newer one.** The dialog reads the list when it opens. A version that arrives while it is open is replaced and stays in the history.
- **At most 100 open conflicts are listed**, the oldest first. The next ones appear when these are decided.
- **The name of a device is its own claim.** It is a label, like the owner.
- **The web page sends no `Idempotency-Key`.** A small upload that a person repeats there after a lost answer creates one more version.
- **Devices are not told at once.** They ask. With `--watch 5` a change arrives up to five seconds later.
- **A device cannot hold two names that differ only in upper and lower case**, or names that Windows forbids. It reports them and leaves them on the server.
- **Empty files that are renamed on a device** become new files, because their content identifies nothing.
- **Every version costs its full size.** There is no comparison with the version before.
- **Nothing limits the number of versions.** Somebody who saves every minute keeps 43,200 versions for 30 days.
- **Backups are manual**, not encrypted, and as safe as the disk they are on.
- **Orphans of small uploads are not cleaned up automatically.** The check finds them, and a person decides.
- **The normal check does not read contents.** It compares keys and sizes. `--read` finds changed bytes of the same length and takes as long as reading everything.
- **The check keeps all keys in memory.** With 200,000 rows its process reached a peak of 146 MiB, in a container that is limited to 128 MiB of real memory. A larger store needs a check that works in slices.
- **Rows of closed uploads are kept** and never removed. They are small, and they explain what happened.
- **Bytes can still go missing later**, for example through disk damage. The API then answers `500 object_missing`.
- **No fairness.** One client can hold all five places. Owners are only labels, so a limit per owner would protect nobody.
- **No redundancy.** One disk, one machine, one copy, unless you make a backup and move it away.
