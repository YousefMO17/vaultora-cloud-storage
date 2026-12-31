<p align="center"><img src="services/api/app/static/mark.svg" width="72" alt=""></p>
<h1 align="center">Vaultora</h1>
<p align="center">A file storage platform built in ten milestones, one tested step at a time.</p>
<p align="center"><a href="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml"><img src="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml/badge.svg" alt="CI status"></a></p>

**Status: milestone 03 of 10.** You can organise files in folders, move and rename them without copying a byte, and upload files up to 2 GiB that survive a lost connection. The database schema upgrades itself, and a check finds files and bytes that lost each other. It runs on one machine as a local lab. It is not a hosted service and it has no user accounts yet.

![notes.txt inside the folder Maths, below School, with Download, Verify, Rename and Move](docs/images/folders.png)

**[Watch the 33-second demo](docs/media/vaultora-03-demo.mp4)**: a 33 MiB file moves to another folder, and only one database row changes. Earlier: [an upload that survives a killed API](docs/media/vaultora-02-demo.mp4).

## What works today

- Upload, list and download through a web page or the HTTP API.
- **Folders inside folders.** Create, rename, move and delete. A folder with content refuses to be deleted, and a folder cannot be moved into itself.
- **Long lists arrive in pages**, served by an index that matches the query.
- **Numbered schema migrations** run before the API starts. An existing database keeps its data.
- **A consistency check** compares PostgreSQL with the object store and names missing, damaged and orphaned objects.
- Every item belongs to an owner, and the database refuses to mix them. The owner is a test label, not a sign-in.
- **Large files travel in 8 MiB parts**, three at a time. Pause, reload the page or kill the API, then choose the same file again: only the missing parts are sent.
- Each part carries its SHA-256. A damaged part is refused, and the page sends it again.
- A finished upload is read back from storage and checked before it appears in the list.
- A **worker** removes parts that nobody came back for and finishes uploads whose server died at the last step.
- **Verify** downloads a file again and compares its SHA-256 with the one recorded at upload.
- File bytes live in an S3-compatible object store. Names, sizes and hashes live in PostgreSQL.
- Files survive removing and recreating every container.
- When a dependency is down, the API answers with a clear error and a request ID that finds the matching log lines.

## Architecture

![The API keeps names, folders and owners in PostgreSQL and only bytes in RustFS. A one-shot container upgrades the schema first](docs/images/system.svg)

Folders exist only in PostgreSQL. The API stores bytes **first** and records them **second**, for a whole small file and for each part of a large one. A recorded part is therefore really there, and a part without a record is simply sent again. PostgreSQL holds the state of every upload, so a restarted API continues where the old one stopped.

| Diagram | Shows |
|---|---|
| [Runtime](docs/images/runtime.svg) | Containers, networks, ports and volumes |
| [Data model](docs/images/data-model.svg) | Owners, folders, files and what ties them together |
| [Migrations](docs/images/migrations.svg) | When the schema changes and when the start is refused |
| [Move a file](docs/images/move-file.svg) | One row changes, the object store is not asked |
| [Listing with an index](docs/images/index-range.svg) | 5,092 blocks before, 105 after |
| [Consistency check](docs/images/consistency.svg) | How the two stores are compared while they keep working |
| [Upload in parts](docs/images/upload-parts.svg) | From the first request to the verified file |
| [Resume](docs/images/upload-resume.svg) | What happens after a lost connection |
| [Upload states](docs/images/upload-states.svg) | Every state and who may change it |
| [Small upload](docs/images/upload-success.svg), [failed small upload](docs/images/upload-failure.svg), [download](docs/images/download.svg) | The one-request path from milestone 01 |

More detail: [architecture and guarantees](docs/architecture.md).

## Run it

You need Docker with Compose v2 and Python 3.12 or newer. Developed on Windows 11 with Docker Desktop.

```powershell
git clone https://github.com/YousefMO17/vaultora-cloud-storage.git
cd vaultora-cloud-storage
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 init
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 start
```

Open <http://127.0.0.1:8083>. Run `python scripts/make_fixture.py` to create `fixtures/notes.txt` (13 bytes) and `fixtures/big.bin` (33 MiB, five parts).

`init` writes a local `.env` with random passwords. On Linux, the same two steps are `python scripts/init_env.py` and `docker compose up --detach --build --wait`.

| Command | What it does |
|---|---|
| `status` | Shows each container and its health |
| `logs [api\|worker\|migrate\|db\|objects]` | Shows recent logs |
| `migrations` | Shows which schema changes ran, and when |
| `check` | Compares the database with the object store. Changes nothing |
| `stop` | Stops the containers. Files are kept |
| `down` | Removes the containers. Files are kept |
| `cleanup` | Runs one cleanup round now instead of waiting a minute |
| `test` | Runs every test on separate, disposable stacks |
| `reset` | **Deletes every stored file** after you type a confirmation |

### Run an earlier milestone

Every release stays runnable. Each one has its own Compose project, port and volumes, and starting one stops the others without touching their files.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\milestone.ps1 list
powershell -ExecutionPolicy Bypass -File .\scripts\milestone.ps1 start 1
```

Releases never share or move data. To continue with your files from milestone 02, follow [upgrading](docs/upgrading.md).

## HTTP API

| Request | Result |
|---|---|
| `POST /api/uploads` | Starts a large upload from JSON `name` and `size_bytes`. Returns the part size and count |
| `PUT /api/uploads/{id}/parts/{n}` | Stores one part. Needs `Content-Length` and `X-Part-SHA256` |
| `GET /api/uploads/{id}` | Shows which parts arrived |
| `GET /api/uploads` | Lists unfinished uploads |
| `POST /api/uploads/{id}/complete` | Joins, verifies and publishes the file. Repeating it returns the same file |
| `DELETE /api/uploads/{id}` | Cancels an unfinished upload and removes its parts |
| `POST /api/files?folder_id=` | Stores a file of up to 10 MiB in one request |
| `GET /api/files?folder_id=&limit=&cursor=` | Lists one folder, newest first. `X-Next-Cursor` leads to the next page |
| `PATCH /api/files/{id}` | Changes `name`, `folder_id` or both |
| `GET /api/files/{id}/content` | Downloads the bytes |
| `GET /api/folders?parent_id=` | Lists the folders inside one folder, by name |
| `POST /api/folders` | Creates a folder from `name` and `parent_id` |
| `GET /api/folders/{id}/path` | The folder and everything above it |
| `PATCH /api/folders/{id}` | Changes `name`, `parent_id` or both |
| `DELETE /api/folders/{id}` | Deletes an empty folder |
| `GET /api/owners` | The two test owners and the current one |
| `GET /health/live` | The process answers |
| `GET /health/ready` | PostgreSQL and the object store both answer |

Without `folder_id` or `parent_id`, a request means the top level. Every response carries `X-Request-ID`. Interactive documentation is at `/docs`.

## Tests

215 automated tests run on every push: 101 unit, 99 integration against real PostgreSQL and RustFS containers, and 15 in a real browser. They kill the API and the database in the middle of an upload, upgrade old databases, damage the stores on purpose and move two folders into each other at the same moment. See [test evidence](docs/evidence/milestone-03.md) for what was run, where, and what is not covered.

## Known limits

- **One copy of the data.** Everything is on one disk of one machine. This is not high availability and it is not a backup.
- **No sign-in.** The owner is a cookie that anyone can change, so anyone who can open the page can read every file. That is why it listens on `127.0.0.1` only.
- **After a page reload you must choose the file again.** A web page may not reopen a file by itself.
- **Every byte passes through the API**, and at most five parts or small files at a time. One API process is the limit of this design.
- **Uploading the same file again creates a second file.** Repeating a part or a completion is safe, a new upload is new.
- **An orphaned object is still possible for small files** if the database dies right after the bytes are stored. The check finds it. Removing it is a manual step.
- **Files cannot be deleted yet**, and a folder can only be deleted when it is empty. Both need a way back first, which is milestone 04.
- **Schema changes only go forward.** Going back means restoring a backup.
- **Verify in the page stops at 64 MiB**, because the browser hashes a file in memory. Larger files are checked with a download and `Get-FileHash`.

## Roadmap

01 working file journey · 02 large, resumable uploads · 03 folders and consistency checks (this release) · 04 versions and recovery · 05 device sync · 06 offline conflicts · 07 collaborative editing · 08 sharing and authorization · 09 resilience and cost · 10 integrated platform

## Engineering notes

- [Decisions](docs/decisions/) and what would change them
- [Engineering journal](docs/engineering-journal.md): real bugs found while building this

Built with AI assistance: implementation, tests and documentation were written with Claude Code.
