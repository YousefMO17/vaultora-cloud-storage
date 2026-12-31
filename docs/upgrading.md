# Bring the files of milestone 02 into milestone 03

Releases never move data by themselves. Each milestone has its own Compose project and volumes. You only need this page if you want to continue with files you uploaded in milestone 02.

The steps below copy the data and upgrade the **copy**. Milestone 02 stays as it is, so it is also your way back. They were rehearsed on synthetic data: four files and two unfinished uploads arrived with matching hashes. See the [evidence](evidence/milestone-03.md#upgrading-a-copy-of-milestone-02).

You need a copy of version 0.3 that has **never been started**, for example the folder made by `scripts/milestone.ps1 prepare 3`, and the folder of version 0.2. The commands assume `.milestones/m02` and `.milestones/m03`.

1. Stop milestone 02. A copy of a running database is not a backup.

   ```powershell
   docker compose --project-directory .milestones/m02 stop
   ```

2. Use the same passwords. They are stored inside the database volume. Then set `VAULTORA_PORT=8083` in the copied file.

   ```powershell
   Copy-Item .milestones/m02/.env .milestones/m03/.env
   ```

3. Create the empty volumes of milestone 03 without starting anything.

   ```powershell
   docker compose --project-directory .milestones/m03 create db objects
   ```

4. Copy both volumes. The source is mounted read-only.

   ```powershell
   docker run --rm -v vaultora-m02_db-data:/from:ro -v vaultora-m03_db-data:/to postgres:18.7-trixie sh -c "cp -a /from/. /to/"
   ```

   ```powershell
   docker run --rm -v vaultora-m02_object-data:/from:ro -v vaultora-m03_object-data:/to postgres:18.7-trixie sh -c "cp -a /from/. /to/"
   ```

5. Upgrade the copy. `--adopt 2` says: "the tables of migrations 1 and 2 are already there".

   ```powershell
   docker compose --project-directory .milestones/m03 run --rm migrate python -m app.migrate --adopt 2
   ```

6. Start it and compare the two stores.

   ```powershell
   docker compose --project-directory .milestones/m03 up --detach --build --wait
   ```

   ```powershell
   docker compose --project-directory .milestones/m03 exec worker python -m app.check
   ```

Without step 5 the start stops with `This database has tables but no history`, and nothing is changed.

Files of milestone 01 can take the same road with `--adopt 1`. An automated test covers the database part of both paths. The full copy was only rehearsed from milestone 02.
