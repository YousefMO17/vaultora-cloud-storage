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

Local run: **47 passed in 66.60 seconds** (three parallel workers, each test file on its own disposable stack). The same suite runs in [GitHub Actions](https://github.com/YousefMO17/vaultora-cloud-storage/actions/workflows/ci.yml) on every push.

| File | Tests | What it proves |
|---|---|---|
| `tests/unit/test_files.py` | 18 | Write order, compensation decisions, name and size checks |
| `tests/unit/test_setup.py` | 6 | Settings, secret generation, the fixture, the PowerShell helper |
| `tests/integration/test_journey.py` | 13 | The full journey, exact bytes, refused input, published ports, database rights |
| `tests/integration/test_database_failure.py` | 2 | A rejected row is compensated. A database outage is reported and recovers |
| `tests/integration/test_store_failure.py` | 2 | A missing object and an object store outage |
| `tests/integration/test_persistence.py` | 1 | Files survive removing every container |
| `tests/e2e/test_browser.py` | 5 | Upload, verify and download in a real browser, outages, a phone-size screen |

## One upload, followed by its request ID

`notes.txt` contains exactly the 13 bytes of `Hello Youssef`.

```text
09:11:22.653  object_stored       request 989c3af7…  file 132fdeca…  13 bytes
09:11:22.657  metadata_committed  request 989c3af7…  file 132fdeca…
09:11:22.659  request             request 989c3af7…  POST /api/files  201  27.2 ms
```

## One upload while the database was stopped

```text
09:11:36.668  object_stored    request 76d5de02…  file 1a63e707…  13 bytes
09:11:42.669  orphan_possible  request 76d5de02…  file 1a63e707…
09:11:42.671  request          request 76d5de02…  POST /api/files  503  6033.4 ms
```

After the database returned, the store held two objects and the table held one row. The second object is a real orphan, as documented.

![The page while the database is stopped](../images/database-down.png)

## Not covered

- Load, concurrency and throughput. No performance claim is made.
- Sudden power loss. Only orderly container stops were tested.
- Disk full, disk corruption, and a machine with less memory.
- Installation on a Windows machine that has never had Docker.
- Firefox and Safari.
