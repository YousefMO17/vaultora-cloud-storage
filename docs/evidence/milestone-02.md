# Test evidence: milestone 02

Recorded on 2026-12-31. Identifiers and file contents are synthetic. The [milestone 01 evidence](milestone-01.md) describes that release and still applies to small files.

## Environment

| | |
|---|---|
| Machine | Windows 11, AMD Ryzen 7 260, 16 GB RAM |
| Docker | Engine 29.10.1, Compose 5.8.1, 8 GB available to containers |
| Browser | Microsoft Edge, driven by Playwright 1.66.1 |
| CI | GitHub Actions, `ubuntu-24.04`, Google Chrome |

## Result

Local run: **115 passed in 87.14 seconds** (six parallel workers, each test file on its own disposable stack). The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push. The 50 tests of milestone 01 are still part of it.

| File | Tests | What it proves |
|---|---|---|
| `tests/unit/test_uploads.py` | 34 | Part sizes, hashing in one pass, the order of completion and cancellation, slow and trickling senders |
| `tests/integration/test_large_uploads.py` | 16 | Any order, repeats, parallel completion, damaged and wrong parts, limits, memory |
| `tests/integration/test_interrupted_uploads.py` | 10 | API kill, cut and silent connections, store outage, lost parts, expiry, the worker |
| `tests/e2e/test_large_uploads_page.py` | 4 | Reload and resume, the wrong file, a short failure, a server that disappears |
| Milestone 01 files | 51 | The small-file journey, unchanged. One test was added for the image build |

## Pause, reload, continue

`big.bin` is 33 MiB: four parts of 8 MiB and one of 1 MiB. The browser's upload speed was limited to 2.5 MB/s to make the pause visible.

![Three of five parts stored after a page reload](../images/resume.png)

After choosing the file again, the browser sent these requests and no other part:

```text
GET /api/uploads/<id>
PUT /api/uploads/<id>/parts/5
PUT /api/uploads/<id>/parts/4
POST /api/uploads/<id>/complete
Uploaded big.bin: 5 parts verified, 3 already stored, 9437184 bytes sent now.
```

The API log of the whole upload. The two `499` lines are the parts that were on the way when Pause was pressed.

```text
10:54:32.280  upload_started    request df726c03…  33 MiB announced
10:54:42.572  part_stored       request 089efe77…  part 1, 8388608 bytes
10:54:42.573  request           request 089efe77…  PUT …/parts/1  200  10229.6 ms
10:54:42.593  part_stored       request a7225cbd…  part 2, 8388608 bytes
10:54:42.594  request           request a7225cbd…  PUT …/parts/2  200  10240.6 ms
10:54:42.597  part_stored       request a8d39b14…  part 3, 8388608 bytes
10:54:42.598  request           request a8d39b14…  PUT …/parts/3  200  10234.3 ms
10:54:43.176  request           request 30907fcb…  PUT …/parts/4  499  573.8 ms
10:54:43.177  request           request c223509a…  PUT …/parts/5  499  569.4 ms
10:54:46.361  part_stored       request 510e1f9e…  part 5, 1048576 bytes
10:54:46.363  request           request 510e1f9e…  PUT …/parts/5  200  57.4 ms
10:54:46.499  part_stored       request abeb5892…  part 4, 8388608 bytes
10:54:46.499  request           request abeb5892…  PUT …/parts/4  200  171.9 ms
10:54:46.669  upload_completed  request 61660c58…  joined, read back, listed
10:54:46.672  request           request 61660c58…  POST …/complete  201  168.3 ms
```

The database counted 34,603,008 received bytes for a file of 34,603,008 bytes: no stored part was sent twice.

## 500 MiB with an API kill

One run on the same laptop, with a script that sends three parts at a time.

| Step | Observed |
|---|---|
| First 40 of 63 parts sent, then `docker compose kill api` | 40 parts still recorded after the restart |
| Remaining 23 parts | 188,743,680 bytes sent |
| Total received by the server | 524,288,000 bytes, equal to the file size |
| SHA-256 after completion and after download | Equal to the original |
| Highest memory of the API container during the run | 112 MiB of its 256 MiB limit |

This shows that resuming and the memory limit work at this size. It is not a throughput benchmark.

## A slow connection

The browser's upload speed was limited to 168,750 bytes per second (1.35 Mbps), and `big.bin` was uploaded.

| Version | Observed |
|---|---|
| 60 seconds allowed for a whole part | All three parts refused with `408` after 60 seconds. Nothing was stored |
| 60 seconds of silence allowed (released) | The first three parts took 149 seconds each. The upload finished after 207 seconds, with no part sent twice |

## Cancel while the object store is down

```text
DELETE /api/uploads/<id>   204   the user is not kept waiting
cleanup_postponed                the store did not answer
cleanup_failed                   a worker round during the outage changes nothing
storage_cleared                  the next round after the outage removes the part
```

## Demo recording

[`vaultora-02-demo.mp4`](../media/vaultora-02-demo.mp4) records the real page in real time. The API is stopped with `docker compose kill` during the recording, and the upload speed is limited to 4 MB/s. The captions were added afterwards.

## A fresh clone

The published repository was cloned into an empty folder and started by following the README, with the base images already downloaded.

| Step | Observed |
|---|---|
| Clone, `init`, `start` | All four services healthy after 18 seconds |
| Upload `big.bin` in parts | SHA-256 equal to the original |
| `stop`, then `up`; `down`, then `up` | The file and the two stored parts of an unfinished upload are still there |
| Copy both volumes while stopped, restore them into a separate project | The restored copy returns the same file, and the unfinished upload was completed there. The original kept its own state |
| `vaultora.ps1 test` | 113 passed in 98.66 seconds. The two newest tests were added afterwards |

## Not covered

- A file of the full 2 GiB. The largest file sent was 500 MiB.
- Slow or lossy real networks. Interruptions were made by killing processes, cutting sockets and blocking requests in the browser.
- Sudden power loss, a full disk, and disk corruption.
- Many clients at once for a long time. No performance claim is made.
- Firefox and Safari.
