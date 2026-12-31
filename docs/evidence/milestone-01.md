# Test evidence: milestone 01

Recorded on 2026-12-31. Identifiers and file contents are synthetic.

## Environment

| | |
|---|---|
| Machine | Windows 11, AMD Ryzen 7 260, 16 GB RAM |
| Docker | Engine 29.10.1, Compose 5.8.1, 8 GB available to containers |
| Browser | Microsoft Edge, driven by Playwright 1.66.1 |
| CI | GitHub Actions, `ubuntu-24.04`, Google Chrome |

## Result

Local run: **50 passed in 69.02 seconds** (three parallel workers, each test file on its own disposable stack). The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push.

| File | Tests | What it proves |
|---|---|---|
| `tests/unit/test_files.py` | 18 | Write order, compensation decisions, name and size checks |
| `tests/unit/test_setup.py` | 8 | Settings, secret generation, the fixture, the PowerShell helper |
| `tests/integration/test_journey.py` | 14 | The full journey, exact bytes, refused input, the parallel upload limit, published ports, database rights |
| `tests/integration/test_database_failure.py` | 2 | A rejected row is compensated. A database outage is reported and recovers |
| `tests/integration/test_store_failure.py` | 2 | A missing object and an object store outage |
| `tests/integration/test_persistence.py` | 1 | Files survive removing every container |
| `tests/e2e/test_browser.py` | 5 | Upload, verify and download in a real browser, outages, a phone-size screen |

## One upload, followed by its request ID

`notes.txt` contains exactly the 13 bytes of `Hello Youssef`.

```text
09:17:03.815  object_stored       request 5671c8f9…  file 01fe7ea5…  13 bytes
09:17:03.818  metadata_committed  request 5671c8f9…  file 01fe7ea5…
09:17:03.819  request             request 5671c8f9…  POST /api/files  201  22.9 ms
```

## One upload while the database was stopped

```text
09:17:19.720  object_stored       request 225614f8…  file e46f13b3…  13 bytes
09:17:25.722  orphan_possible     request 225614f8…  file e46f13b3…
09:17:25.724  request             request 225614f8…  POST /api/files  503  6028.6 ms
```

After the database returned, the store held two objects and the table held one row. The second object is a real orphan, as documented.

![The page while the database is stopped](../images/database-down.png)

## Parallel uploads

One run per row, files of about 10 MB, against a separate stack on the same laptop.

| Sent at once | Stored | Asked to wait (`503 server_busy`) |
|---|---|---|
| 1 | 1 | 0 |
| 4 | 4 | 0 |
| 6 | 5 | 1 |
| 12 | 5 | 7 |
| 24 | 5 | 19 |

This shows that the limit holds. It is not a throughput benchmark.

## A fresh clone

The published repository was cloned into an empty folder and started by following the README, with Docker images already downloaded.

| Step | Observed |
|---|---|
| `init`, then `start` | All three services healthy in 12 seconds |
| Upload and download `notes.txt` | Identical SHA-256 |
| `stop`, then `start` | The file is still readable |
| `vaultora.ps1 test` | 50 passed in 67.44 seconds |
| Copy both volumes while stopped, then restore them into a separate project | The restored copy lists and returns the same 13 bytes. The original kept running |

## Demo recording

[`vaultora-01-demo.mp4`](../media/vaultora-01-demo.mp4) records the real page in real time. The database is stopped and started with `docker compose` during the recording. The captions were added afterwards.

## Not covered

- Sustained load and throughput. No performance claim is made.
- Sudden power loss. Only orderly container stops were tested.
- Disk full, disk corruption, and a machine with less memory.
- Installation on a Windows machine that has never had Docker.
- Firefox and Safari.
