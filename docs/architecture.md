# Architecture and guarantees

This page describes milestone 02 as implemented.

## Parts

| Service | Process | Image | Internal port | Host port | Stored state | Health signal |
|---|---|---|---|---|---|---|
| `api` | uvicorn running FastAPI | built from `services/api` | 8000 | `127.0.0.1:8082` | none | `/health/ready` |
| `worker` | `python -m app.worker` | the same image | none | none | none | a cleanup round succeeded in the last three minutes |
| `db` | PostgreSQL 18.7 | `postgres:18.7-trixie` | 5432 | none | volume `db-data` | `pg_isready` over TCP |
| `objects` | RustFS 1.1.0 | `rustfs/rustfs:1.1.0` | 9000 | none | volume `object-data` | `/health/ready` |

![Runtime](images/runtime.svg)

The API joins two networks. `edge` lets Docker publish its port. `backend` is internal: `db`, `objects` and `worker` have no published port and no route to the internet.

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
- The API's database role cannot delete a row or change a finished file.

## Not guaranteed

- **A new upload of the same file is a new file.** Repeats are recognised inside one upload only.
- **Orphans of small uploads are not cleaned up.** Reconciliation belongs to milestone 03.
- **Rows of closed uploads are kept** and never removed. They are small, and they explain what happened.
- **Bytes can still go missing later**, for example through disk damage. The API then answers `500 object_missing`.
- **No fairness.** One client can hold all five places. There are no accounts yet, so there is nobody to be fair to.
- **No redundancy.** One disk, one machine, one copy.
