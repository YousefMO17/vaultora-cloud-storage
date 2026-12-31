# Bring files of an earlier milestone into milestone 04

Releases never move data by themselves. Each milestone has its own Compose project and volumes. You only need this page if you want to continue with files you uploaded earlier.

The steps below copy the data of milestone 03 and upgrade the **copy**. Milestone 03 stays as it is, so it is also your way back. They were rehearsed on synthetic data: four files and one unfinished upload arrived with matching hashes. See the [evidence](evidence/milestone-04.md#upgrading-a-copy-of-milestone-03).

You need a copy of version 0.4 that has **never been started**, for example the folder made by `scripts/milestone.ps1 prepare 4`, and the folder of version 0.3. The commands assume `.milestones/m03` and `.milestones/m04`.

1. Stop milestone 03. A copy of a running database is not a backup.

   ```powershell
   docker compose --project-directory .milestones/m03 stop
   ```

2. Use the same passwords. They are stored inside the database volume. Then set `VAULTORA_PORT=8084` in the copied file.

   ```powershell
   Copy-Item .milestones/m03/.env .milestones/m04/.env
   ```

3. Create the empty volumes of milestone 04 without starting anything.

   ```powershell
   docker compose --project-directory .milestones/m04 create db objects
   ```

4. Copy both volumes. The source is mounted read-only.

   ```powershell
   docker run --rm -v vaultora-m03_db-data:/from:ro -v vaultora-m04_db-data:/to postgres:18.7-trixie sh -c "cp -a /from/. /to/"
   ```

   ```powershell
   docker run --rm -v vaultora-m03_object-data:/from:ro -v vaultora-m04_object-data:/to postgres:18.7-trixie sh -c "cp -a /from/. /to/"
   ```

5. Start it. Migrations 5, 6 and 7 run by themselves. Then compare the two stores and read every byte.

   ```powershell
   docker compose --project-directory .milestones/m04 up --detach --build --wait
   ```

   ```powershell
   docker compose --project-directory .milestones/m04 exec worker python -m app.check --read
   ```

## What looks different afterwards

- Every file is version 1 of itself.
- Earlier releases allowed two files with the same name in one folder. The newest keeps the name. The others get the first eight characters of their id added, for example `notes (8413b4b6).txt`. Nothing is merged or removed.

## From milestone 01 or 02

Those databases have no migration history. Follow the same steps with their folder and volumes (the project of milestone 01 is called `vaultora`), and run this before step 5. The number is the milestone you come from:

```powershell
docker compose --project-directory .milestones/m04 run --rm migrate python -m app.migrate --adopt 2
```

Without it the start stops with `This database has tables but no history`, and nothing is changed. An automated test covers the database part of both paths. The full copy was rehearsed from milestone 02 to 03 and from 03 to 04.
