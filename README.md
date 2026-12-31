<p align="center"><img src="services/api/app/static/mark.svg" width="72" alt=""></p>
<h1 align="center">Vaultora</h1>
<p align="center">A file storage platform built in ten milestones, one tested step at a time.</p>
<p align="center"><a href="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml"><img src="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml/badge.svg" alt="CI status"></a></p>

**Status: milestone 01 of 10.** You can upload a file in the browser, list it, download it, and verify that the bytes that come back are identical to the bytes you sent. It runs on one machine as a local lab. It is not a hosted service and it has no user accounts yet.

![Vaultora after uploading and verifying notes.txt](docs/images/verified.png)

**[Watch the 39-second demo](docs/media/vaultora-01-demo.mp4)**: upload, verify, a real database stop, and recovery.

## What works today

- Upload, list and download through a web page or the HTTP API.
- **Verify** downloads a file again and compares its SHA-256 with the one recorded at upload.
- File bytes live in an S3-compatible object store. Names, sizes and hashes live in PostgreSQL.
- Files survive removing and recreating every container.
- When a dependency is down, the API answers with a clear error and a request ID that finds the matching log lines.

## Architecture

![The browser sends bytes to the API, which writes the object to RustFS and then the row to PostgreSQL](docs/images/system.svg)

The API writes the bytes **first** and the metadata **second**, so a file appears in the list only after its bytes are stored. The two stores do not share a transaction. If the second write fails, the API checks whether the row exists and deletes the new object only when it is certain that it does not.

| Diagram | Shows |
|---|---|
| [Runtime](docs/images/runtime.svg) | Containers, networks, ports and volumes |
| [Successful upload](docs/images/upload-success.svg) | The order of every step |
| [Failed upload](docs/images/upload-failure.svg) | What is cleaned up, and what is not |
| [Download](docs/images/download.svg) | From row to object to browser |
| [Data model](docs/images/data-model.svg) | The table, the object and the link between them |

More detail: [architecture and guarantees](docs/architecture.md).

## Run it

You need Docker with Compose v2 and Python 3.12 or newer. Developed on Windows 11 with Docker Desktop.

```powershell
git clone https://github.com/YousefMO17/vaultora-cloud-storage.git
cd vaultora-cloud-storage
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 init
powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 start
```

Open <http://127.0.0.1:8080>. To create a small file to try, run `python scripts/make_fixture.py` and upload `fixtures/notes.txt`.

`init` writes a local `.env` with random passwords. On Linux, the same two steps are `python scripts/init_env.py` and `docker compose up --detach --build --wait`.

| Command | What it does |
|---|---|
| `status` | Shows each container and its health |
| `logs [api\|db\|objects]` | Shows recent logs |
| `stop` | Stops the containers. Files are kept |
| `down` | Removes the containers. Files are kept |
| `test` | Runs every test on separate, disposable stacks |
| `reset` | **Deletes every stored file** after you type a confirmation |

## HTTP API

| Request | Result |
|---|---|
| `POST /api/files` | Stores the multipart field `file` and returns `201` with its metadata |
| `GET /api/files` | Lists the 100 newest files |
| `GET /api/files/{id}/content` | Downloads the bytes |
| `GET /health/live` | The process answers |
| `GET /health/ready` | PostgreSQL and the object store both answer |

Every response carries `X-Request-ID`. Interactive documentation is at `/docs`.

## Tests

50 automated tests run on every push: 26 unit, 19 integration against real PostgreSQL and RustFS containers, and 5 in a real browser. They include stopping the database and the object store while the system is in use. See [test evidence](docs/evidence/milestone-01.md) for what was run, where, and what is not covered.

## Known limits

- **One copy of the data.** Everything is on one disk of one machine. This is not high availability and it is not a backup.
- **No sign-in.** Anyone who can open the page can read every file, which is why it listens on `127.0.0.1` only.
- **A retried upload creates a second file.** The API does not recognise repeats yet.
- **An orphaned object is possible** if the database is unreachable right after the bytes are stored. It is logged, not cleaned up.
- **10 MiB per file, five uploads at a time.** Large and resumable uploads are milestone 02.

## Roadmap

01 working file journey (this release) · 02 large, resumable uploads · 03 folders and consistency checks · 04 versions and recovery · 05 device sync · 06 offline conflicts · 07 collaborative editing · 08 sharing and authorization · 09 resilience and cost · 10 integrated platform

## Engineering notes

- [Decisions](docs/decisions/) and what would change them
- [Engineering journal](docs/engineering-journal.md): real bugs found while building this

Built with AI assistance: implementation, tests and documentation were written with Claude Code.
