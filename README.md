<p align="center"><img src="services/api/app/static/mark.svg" width="72" alt=""></p>
<h1 align="center">Vaultora</h1>
<p align="center">A file storage platform built in ten milestones, one tested step at a time.</p>
<p align="center"><a href="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml"><img src="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml/badge.svg" alt="CI status"></a></p>

**Status: milestone 02 of 10.** You can upload files up to 2 GiB, pause, lose the connection or restart the server, and continue from the parts that already arrived. Every file is verified before it is listed. It runs on one machine as a local lab. It is not a hosted service and it has no user accounts yet.

![After a page reload, big.bin is listed as unfinished with 3 of 5 parts stored and a Resume button](docs/images/resume.png)

**[Watch the 45-second demo](docs/media/vaultora-02-demo.mp4)**: the API is killed in the middle of an upload, and the upload continues.

## What works today

- Upload, list and download through a web page or the HTTP API.
- **Large files travel in 8 MiB parts**, three at a time. Pause, reload the page or kill the API, then choose the same file again: only the missing parts are sent.
- Each part carries its SHA-256. A damaged part is refused, and the page sends it again.
- A finished upload is read back from storage and checked before it appears in the list.
- A **worker** removes parts that nobody came back for and finishes uploads whose server died at the last step.
- **Verify** downloads a file again and compares its SHA-256 with the one recorded at upload.
- File bytes live in an S3-compatible object store. Names, sizes and hashes live in PostgreSQL.
- Files survive removing and recreating every container.
- When a dependency is down, the API answers with a clear error and a request ID that finds the matching log lines.

## Architecture

![The browser sends parts to the API, which stores each part in RustFS and then records it in PostgreSQL. A worker cleans up](docs/images/system.svg)

The API stores bytes **first** and records them **second**, for a whole small file and for each part of a large one. A recorded part is therefore really there, and a part without a record is simply sent again. PostgreSQL holds the state of every upload, so a restarted API continues where the old one stopped.

| Diagram | Shows |
|---|---|
| [Runtime](docs/images/runtime.svg) | Containers, networks, ports and volumes |
| [Upload in parts](docs/images/upload-parts.svg) | From the first request to the verified file |
| [Resume](docs/images/upload-resume.svg) | What happens after a lost connection |
| [Upload states](docs/images/upload-states.svg) | Every state and who may change it |
| [Small upload](docs/images/upload-success.svg), [failed small upload](docs/images/upload-failure.svg), [download](docs/images/download.svg) | The one-request path from milestone 01 |
| [Data model](docs/images/data-model.svg) | The tables, the object and the links between them |

More detail: [architecture and guarantees](docs/architecture.md).

## Run it

You need Docker with Compose v2 and Python 3.12 or newer. Developed on Windows 11 with Docker Desktop.

```powershell
git clone https://github.com/YousefMO17/vaultora-cloud-storage.git
cd vaultora-cloud-storage
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 init
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 start
```

Open <http://127.0.0.1:8082>. Run `python scripts/make_fixture.py` to create `fixtures/notes.txt` (13 bytes) and `fixtures/big.bin` (33 MiB, five parts).

`init` writes a local `.env` with random passwords. On Linux, the same two steps are `python scripts/init_env.py` and `docker compose up --detach --build --wait`.

| Command | What it does |
|---|---|
| `status` | Shows each container and its health |
| `logs [api\|worker\|db\|objects]` | Shows recent logs |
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

## HTTP API

| Request | Result |
|---|---|
| `POST /api/uploads` | Starts a large upload from JSON `name` and `size_bytes`. Returns the part size and count |
| `PUT /api/uploads/{id}/parts/{n}` | Stores one part. Needs `Content-Length` and `X-Part-SHA256` |
| `GET /api/uploads/{id}` | Shows which parts arrived |
| `GET /api/uploads` | Lists unfinished uploads |
| `POST /api/uploads/{id}/complete` | Joins, verifies and publishes the file. Repeating it returns the same file |
| `DELETE /api/uploads/{id}` | Cancels an unfinished upload and removes its parts |
| `POST /api/files` | Stores a file of up to 10 MiB in one request |
| `GET /api/files` | Lists the 100 newest files |
| `GET /api/files/{id}/content` | Downloads the bytes |
| `GET /health/live` | The process answers |
| `GET /health/ready` | PostgreSQL and the object store both answer |

Every response carries `X-Request-ID`. Interactive documentation is at `/docs`.

## Tests

113 automated tests run on every push: 59 unit, 45 integration against real PostgreSQL and RustFS containers, and 9 in a real browser. They kill the API during an upload, stop each store, cut connections and send damaged parts. See [test evidence](docs/evidence/milestone-02.md) for what was run, where, and what is not covered.

## Known limits

- **One copy of the data.** Everything is on one disk of one machine. This is not high availability and it is not a backup.
- **No sign-in.** Anyone who can open the page can read every file, which is why it listens on `127.0.0.1` only.
- **After a page reload you must choose the file again.** A web page may not reopen a file by itself.
- **Every byte passes through the API**, and at most five parts or small files at a time. One API process is the limit of this design.
- **Uploading the same file again creates a second file.** Repeating a part or a completion is safe, a new upload is new.
- **An orphaned object is still possible for small files** if the database is unreachable right after the bytes are stored. It is logged, not cleaned up. The worker covers large uploads only.
- **Verify in the page stops at 64 MiB**, because the browser hashes a file in memory. Larger files are checked with a download and `Get-FileHash`.

## Roadmap

01 working file journey · 02 large, resumable uploads (this release) · 03 folders and consistency checks · 04 versions and recovery · 05 device sync · 06 offline conflicts · 07 collaborative editing · 08 sharing and authorization · 09 resilience and cost · 10 integrated platform

## Engineering notes

- [Decisions](docs/decisions/) and what would change them
- [Engineering journal](docs/engineering-journal.md): real bugs found while building this

Built with AI assistance: implementation, tests and documentation were written with Claude Code.
