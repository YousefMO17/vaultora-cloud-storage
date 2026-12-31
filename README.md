<p align="center"><img src="services/api/app/static/mark.svg" width="72" alt=""></p>
<h1 align="center">Vaultora</h1>
<p align="center">A file storage platform built in ten milestones, one tested step at a time.</p>
<p align="center"><a href="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml"><img src="https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml/badge.svg" alt="CI status"></a></p>

**Status: milestone 06 of 10.** Two devices can edit the same file without a connection. Both results are kept, on both devices, until somebody chooses. Nothing is overwritten silently. Every upload of the same name is kept as a version, deleted files wait in a trash, and large files survive a lost connection. It runs on one machine as a local lab. It is not a hosted service and it has no user accounts yet.

![Two versions of one file side by side, with the different lines marked and a button under each](docs/images/conflict-dialog.png)

**[Watch the 42-second demo](docs/media/vaultora-06-demo.mp4)**: two devices edit one file offline, and nobody loses a word. Earlier: [two devices find each other again](docs/media/vaultora-05-demo.mp4), [a file is overwritten and comes back](docs/media/vaultora-04-demo.mp4), [moving 33 MiB by changing one row](docs/media/vaultora-03-demo.mp4), [an upload that survives a killed API](docs/media/vaultora-02-demo.mp4).

## What works today

- Upload, list and download through a web page or the HTTP API.
- **Conflicts are noticed, not decided.** Every edit names the version it was made from. If somebody else was faster, the edit is kept beside the original, and the page shows both with their differences marked.
- **Three answers**, in the page or on the command line: keep the original, keep the other one, keep both. An answer about a version that has changed meanwhile is refused.
- **Device sync.** A small program keeps a folder equal to the vault, in both directions: new, changed, renamed and deleted files and folders. Two of them converge.
- **A change feed** answers "what is new since my last question?" with one request. It never skips a change and needs no special case after a long time offline.
- **A lost answer causes no duplicate.** Each upload of a device carries a number, so the server recognises a repetition.
- The web page shows what a device has changed, without a reload.
- **Versions.** The same name in the same folder becomes version 2. Every version can be downloaded or restored, and a restore copies no bytes and hides nothing.
- **A trash.** Files, and whole folders with their files, can be brought back for 30 days, to the place they came from.
- **Retention.** A worker removes old versions and old trash. It never removes bytes that another version still uses.
- **Backup and drill.** One command saves everything outside of the vault. Another restores it into a disposable copy and compares every byte.
- **Folders inside folders.** Create, rename, move and delete. A folder cannot be moved into itself.
- **Long lists arrive in pages**, served by an index that matches the query.
- **Numbered schema migrations** run before the API starts. An existing database keeps its data.
- **A consistency check** compares PostgreSQL with the object store and names missing, damaged and orphaned objects. With `--read` it reads every byte.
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

![The API keeps names, versions and folders in PostgreSQL and only bytes in RustFS. Devices and the page talk only to the API](docs/images/system.svg)

Folders and versions exist only in PostgreSQL. An object is written once and never overwritten. The API stores bytes **first** and records them **second**, for a whole small file and for each part of a large one. A recorded part is therefore really there, and a part without a record is simply sent again. PostgreSQL holds the state of every upload, so a restarted API continues where the old one stopped.

| Diagram | Shows |
|---|---|
| [Runtime](docs/images/runtime.svg) | Containers, networks, ports and volumes |
| [Data model](docs/images/data-model.svg) | The tables of this release |
| [A conflict](docs/images/conflict.svg) | Two edits of version 1, and what becomes of them |
| [The comparison](docs/images/base-check.svg) | How the server decides whether an upload is a conflict |
| [The three answers](docs/images/conflict-decisions.svg) | What each one does with both files |
| [A late decision](docs/images/late-decision.svg) | Why an answer names the versions it compared |
| [Change feed](docs/images/change-feed.svg) | Each item once, in its state of now |
| [Order of changes](docs/images/change-order.svg) | How a device could miss a change, and why it cannot |
| [Three descriptions](docs/images/three-states.svg) | How a device knows which side has changed |
| [One round](docs/images/sync-round.svg) | The five steps of a device |
| [A lost answer](docs/images/lost-answer.svg) | One upload, one version, whatever the line does |
| [Versions](docs/images/versions.svg) | Three versions that need only two objects |
| [Life of a file](docs/images/file-life.svg) | Listed, in the trash, gone |
| [Retention](docs/images/retention.svg) | Two stores change without a shared transaction |
| [Versions or a backup](docs/images/versioning-or-backup.svg) | What each one can undo, and what it cannot |
| [Backup](docs/images/backup.svg) | Why the vault may keep working meanwhile |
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

Open <http://127.0.0.1:8086>. Run `python scripts/make_fixture.py` to create `fixtures/notes.txt` (13 bytes) and `fixtures/big.bin` (33 MiB, five parts).

`init` writes a local `.env` with random passwords. On Linux, the same two steps are `python scripts/init_env.py` and `docker compose up --detach --build --wait`.

| Command | What it does |
|---|---|
| `status` | Shows each container and its health |
| `logs [api\|worker\|migrate\|db\|objects]` | Shows recent logs |
| `migrations` | Shows which schema changes ran, and when |
| `check` | Compares the database with the object store. Changes nothing |
| `backup <folder>` | Saves the database and every object into a new folder |
| `drill <folder>` | Restores that backup into a disposable copy, reads every byte and removes the copy |
| `stop` | Stops the containers. Files are kept |
| `down` | Removes the containers. Files are kept |
| `cleanup` | Runs one cleanup round now instead of waiting a minute |
| `test` | Runs every test on separate, disposable stacks |
| `reset` | **Deletes every stored file** after you type a confirmation |

### Two devices on one computer

A device is a normal folder and a program that keeps it in sync. It uses only Python's standard library. Start each one in its own terminal, from the repository folder:

```powershell
python -m device sync devices/laptop --watch 2
```

```powershell
python -m device sync devices/desktop --watch 2
```

Now create, edit, rename or delete files in `devices/laptop` with any program. `Ctrl+C` stops a device. Without `--watch` it syncs once.

| Command | What it does |
|---|---|
| `python -m device compare devices/laptop devices/desktop` | Reads every byte of both folders and lists the differences |
| `python -m device status devices/laptop` | Shows what the device remembers |

### Try a conflict

Stop both devices with `Ctrl+C`, change the same file in both folders, and sync them one after the other. The second one says `conflict`. Open the page, or stay on the command line:

```powershell
python -m device conflicts devices/desktop
```

```powershell
python -m device resolve devices/desktop --file notes.txt --keep both
```

`--file` is the path of either half inside the folder. `--keep` is `original`, `other` or `both`.

Use new, empty folders. **A device deletes in the vault what you delete in its folder.** The file is then in the trash.

### Run an earlier milestone

Every release stays runnable. Each one has its own Compose project, port and volumes, and starting one stops the others without touching their files.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\milestone.ps1 list
powershell -ExecutionPolicy Bypass -File .\scripts\milestone.ps1 start 1
```

Releases never share or move data. To continue with your files from an earlier milestone, follow [upgrading](docs/upgrading.md).

## HTTP API

| Request | Result |
|---|---|
| `POST /api/uploads` | Starts a large upload from JSON `name` and `size_bytes`, with an optional `base` and `device`. Returns the part size and count |
| `PUT /api/uploads/{id}/parts/{n}` | Stores one part. Needs `Content-Length` and `X-Part-SHA256` |
| `GET /api/uploads/{id}` | Shows which parts arrived |
| `GET /api/uploads` | Lists unfinished uploads |
| `POST /api/uploads/{id}/complete` | Joins, verifies and publishes the file. Repeating it returns the same file |
| `DELETE /api/uploads/{id}` | Cancels an unfinished upload and removes its parts |
| `GET /api/changes?cursor=&limit=` | What has changed since `cursor`, each item once. Without a cursor: everything. `cursor=now`: only a cursor |
| `GET /api/operations/{id}` | What an upload with this `Idempotency-Key` has made, or 404 |
| `POST /api/files?folder_id=&base=&device=` | Stores a file of up to 10 MiB in one request, or its next version. `base` is `new` or `{file id}:{version}`: with it, nothing unseen is replaced, and `conflict_of` in the answer names the other half. With an `Idempotency-Key` header, repeating it is safe |
| `GET /api/conflicts` | Lists open conflicts with both files, the oldest first |
| `POST /api/conflicts/{id}/resolve` | Ends one. Needs `keep` (`original`, `other`, `both`), `original_version` and `other_version` |
| `GET /api/files?folder_id=&limit=&cursor=` | Lists one folder, newest first. `X-Next-Cursor` leads to the next page |
| `PATCH /api/files/{id}` | Changes `name`, `folder_id` or both |
| `GET /api/files/{id}/content?version=` | Downloads the bytes of the current or of an older version |
| `GET /api/files/{id}/versions` | Lists the versions, newest first |
| `POST /api/files/{id}/versions/{n}/restore` | Makes the content of version `n` current again, as a new version |
| `DELETE /api/files/{id}?version=` | Moves a file to the trash. With a version, only if it is the current one |
| `GET /api/trash` | Lists deleted files, their old place and when they expire |
| `POST /api/trash/{id}/restore` | Brings a file back. Accepts a new `name` if the old one is taken |
| `DELETE /api/trash/{id}` | Deletes a file and its versions for good |
| `GET /api/folders?parent_id=` | Lists the folders inside one folder, by name |
| `POST /api/folders` | Creates a folder from `name` and `parent_id` |
| `GET /api/folders/{id}/path` | The folder and everything above it |
| `PATCH /api/folders/{id}` | Changes `name`, `parent_id` or both |
| `DELETE /api/folders/{id}?with_contents=` | Deletes an empty folder. With `true`, also a full one: its files go to the trash |
| `GET /api/owners` | The two test owners and the current one |
| `GET /health/live` | The process answers |
| `GET /health/ready` | PostgreSQL and the object store both answer |

Without `folder_id` or `parent_id`, a request means the top level. Every response carries `X-Request-ID`. Interactive documentation is at `/docs`.

## Tests

392 automated tests run on every push: 139 unit, 223 integration against real PostgreSQL and RustFS containers, and 30 in a real browser. They kill the API and the database in the middle of an upload, upgrade old databases, damage a backup on purpose and restore an undamaged one. Eight edits of the same version arrive together, and all eight must survive. Two devices do random work with random network breaks: they must end up equal, and nothing that nobody replaced by hand may be missing. See [test evidence](docs/evidence/milestone-06.md) for what was run, where, and what is not covered.

## Known limits

- **One copy of the data.** Everything is on one disk of one machine. This is not high availability. Versions are not a backup, and a backup only helps when you make one and move it to another disk.
- **Nothing is merged for you.** Vaultora keeps both edits and shows the different lines of small text files. Combining them is your work.
- **A client that names no base still overwrites**, as in earlier milestones. The page and the device of this release always name it.
- **The devices are a simulation.** They run on the same machine as the vault and were tested on Windows and Linux. They have no installer, and they ask for changes instead of being told.
- **Every version costs its full size**, and nothing limits their number within the 30 days.
- **No sign-in.** The owner is a cookie that anyone can change, so anyone who can open the page can read every file. That is why it listens on `127.0.0.1` only.
- **After a page reload you must choose the file again.** A web page may not reopen a file by itself.
- **Every byte passes through the API**, and at most five parts or small files at a time. One API process is the limit of this design.
- **Uploading the same file again creates another version**, even when nothing changed. Repeating a part, a completion or an upload with the same `Idempotency-Key` is safe. The page does not send that header yet.
- **An orphaned object is still possible for small files** if the database dies right after the bytes are stored. The check finds it. Removing it is a manual step.
- **Schema changes only go forward.** Going back means restoring a backup.
- **Verify in the page stops at 64 MiB**, because the browser hashes a file in memory. Larger files are checked with a download and `Get-FileHash`.

## Roadmap

01 working file journey · 02 large, resumable uploads · 03 folders and consistency checks · 04 versions and recovery · 05 device sync · 06 offline conflicts (this release) · 07 collaborative editing · 08 sharing and authorization · 09 resilience and cost · 10 integrated platform

## Engineering notes

- [Decisions](docs/decisions/) and what would change them
- [Engineering journal](docs/engineering-journal.md): real bugs found while building this

Built with AI assistance: implementation, tests and documentation were written with Claude Code.
