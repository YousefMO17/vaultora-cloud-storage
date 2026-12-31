# Architecture and guarantees

This page describes milestone 03 as implemented.

## Parts

| Service | Process | Image | Internal port | Host port | Stored state | Health signal |
|---|---|---|---|---|---|---|
| `api` | uvicorn running FastAPI | built from `services/api` | 8000 | `127.0.0.1:8083` | none | `/health/ready` |
| `worker` | `python -m app.worker` | the same image | none | none | none | a cleanup round succeeded in the last three minutes |
| `migrate` | `python -m app.migrate`, then it exits | the same image | none | none | none | exit code 0 |
| `db` | PostgreSQL 18.7 | `postgres:18.7-trixie` | 5432 | none | volume `db-data` | `pg_isready` over TCP |
| `objects` | RustFS 1.1.0 | `rustfs/rustfs:1.1.0` | 9000 | none | volume `object-data` | `/health/ready` |

![Runtime](images/runtime.svg)

The API joins two networks. `edge` lets Docker publish its port. `backend` is internal: `db`, `objects`, `worker` and `migrate` have no published port and no route to the internet.

## Where things live

![Data model](images/data-model.svg)

PostgreSQL knows names, folders, owners, sizes and hashes. The object store knows only `files/<id>` and bytes. Renaming or moving changes one row and never an object.

![Moving a file](images/move-file.svg)

Every query asks for the owner as well as the id. The owner comes from a cookie that anyone can write, so this separates data and does not protect it. See [decision 9](decisions/0009-owner-label-before-sign-in.md).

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

Directly before each deletion the database is asked once more. Objects younger than an hour are never treated as orphans.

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
| Nobody returns | The upload expires after 24 hours and the worker removes its parts |

## Guaranteed

- A listed file had its bytes accepted by the object store before it was listed. A large file was also read back and matched.
- Repeating a part, a completion or a cancellation gives the same result as doing it once.
- One upload becomes at most one file, even when several completions run at the same time.
- A request holds at most one part in memory, and at most five uploads or parts are received at once. A silent sender gives its place back after 60 seconds.
- The API's database role can rename and move a finished file. It cannot delete it or change its owner, size, hash or key.
- A folder and everything in it belong to the same owner. The database enforces this.
- Folders form a tree. No sequence of moves creates a loop, even when two requests arrive together.
- Walking through the pages returns every file that existed at the start exactly once.

## Not guaranteed

- **A new upload of the same file is a new file.** Repeats are recognised inside one upload only.
- **Orphans of small uploads are not cleaned up automatically.** The check finds them, and a person decides.
- **The check does not read contents.** It compares keys and sizes. Changed bytes of the same length are found by Verify, one file at a time.
- **The check keeps all keys in memory.** With 200,000 rows its process reached a peak of 146 MiB, in a container that is limited to 128 MiB of real memory. A larger store needs a check that works in slices.
- **Rows of closed uploads are kept** and never removed. They are small, and they explain what happened.
- **Bytes can still go missing later**, for example through disk damage. The API then answers `500 object_missing`.
- **No fairness.** One client can hold all five places. Owners are only labels, so a limit per owner would protect nobody.
- **No redundancy.** One disk, one machine, one copy.
