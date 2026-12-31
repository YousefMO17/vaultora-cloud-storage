# Architecture and guarantees

This page describes milestone 01 as implemented.

## Parts

| Service | Process | Image | Internal port | Host port | Stored state | Health signal |
|---|---|---|---|---|---|---|
| `api` | uvicorn running FastAPI | built from `services/api` | 8000 | `127.0.0.1:8080` | none | `/health/ready` |
| `db` | PostgreSQL 18.7 | `postgres:18.7-trixie` | 5432 | none | volume `db-data` | `pg_isready` over TCP |
| `objects` | RustFS 1.1.0 | `rustfs/rustfs:1.1.0` | 9000 | none | volume `object-data` | `/health/ready` |

![Runtime](images/runtime.svg)

The API joins two networks. `edge` lets Docker publish its port. `backend` is internal: `db` and `objects` have no published port and no route to the internet.

## Upload order

![Successful upload](images/upload-success.svg)

A database transaction cannot include a write to the object store, so one of the two must go first.

| Order | If the process dies between the writes | Visible effect |
|---|---|---|
| Object, then row (chosen) | An object without a row | Wasted space that nobody sees |
| Row, then object | A row without an object | A listed file that cannot be downloaded |

## When the second write fails

![Failed upload](images/upload-failure.svg)

| What the API learns | Action | Log event |
|---|---|---|
| The row does not exist | Delete the object | `upload_compensated` |
| The row exists: the commit succeeded but its reply was lost | Keep the object | `commit_succeeded_late` |
| The database cannot answer | Keep the object | `orphan_possible` |

Deleting on an unknown outcome could destroy the bytes of a committed file. A possible orphan is the smaller harm.

## Guaranteed

- A listed file had its bytes accepted by the object store before it was listed.
- The recorded size and SHA-256 are computed by the server from the bytes it received.
- A failed object write never creates a row.
- The API's database role can read and add rows. It cannot update, delete or drop them.

## Not guaranteed

- **Retries are not deduplicated.** If the response is lost, a second upload creates a second file.
- **Orphans are not cleaned up.** Reconciliation belongs to milestone 03.
- **Bytes can still go missing later**, for example through disk damage. The API then answers `500 object_missing`. The Verify button detects changed bytes.
- **There is a small race in compensation.** If a connection drops while PostgreSQL is still finishing the commit, the check could run before the row becomes visible.
- **No redundancy.** One disk, one machine, one copy.
