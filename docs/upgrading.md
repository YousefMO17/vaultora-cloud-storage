# Bring files of an earlier milestone into milestone 05

Releases never move data by themselves. Each milestone has its own Compose project and volumes. You only need this page if you want to continue with files you uploaded earlier.

The steps below copy the data of milestone 04 and upgrade the **copy**. Milestone 04 stays as it is, so it is also your way back. They were rehearsed on synthetic data: files, an old version, a file in the trash and an unfinished upload arrived with matching hashes. See the [evidence](evidence/milestone-05.md#upgrading-a-copy-of-milestone-04).

You need a copy of version 0.5 that has **never been started**, for example the folder made by `scripts/milestone.ps1 prepare 5`, and the folder of version 0.4. The commands assume `.milestones/m04` and `.milestones/m05`.

1. Stop milestone 04. A copy of a running database is not a backup.

   ```powershell
   docker compose --project-directory .milestones/m04 stop
   ```

2. Use the same passwords. They are stored inside the database volume. Then set `VAULTORA_PORT=8085` in the copied file.

   ```powershell
   Copy-Item .milestones/m04/.env .milestones/m05/.env
   ```

3. Create the empty volumes of milestone 05 without starting anything.

   ```powershell
   docker compose --project-directory .milestones/m05 create db objects
   ```

4. Copy both volumes. The source is mounted read-only.

   ```powershell
   docker run --rm -v vaultora-m04_db-data:/from:ro -v vaultora-m05_db-data:/to postgres:18.7-trixie sh -c "cp -a /from/. /to/"
   ```

   ```powershell
   docker run --rm -v vaultora-m04_object-data:/from:ro -v vaultora-m05_object-data:/to postgres:18.7-trixie sh -c "cp -a /from/. /to/"
   ```

5. Start it. Migrations 8 and 9 run by themselves. Then compare the two stores and read every byte.

   ```powershell
   docker compose --project-directory .milestones/m05 up --detach --build --wait
   ```

   ```powershell
   docker compose --project-directory .milestones/m05 exec worker python -m app.check --read
   ```

## What looks different afterwards

Nothing in the list. Every existing file and folder gets a number in the change feed, so a new device receives the whole vault. Files in the trash are not part of the feed until they are restored.

## From milestone 03

Follow the same steps with `.milestones/m03` and the volumes of `vaultora-m03`. Migrations 5 to 9 run by themselves. Every file is then version 1 of itself. Milestone 03 allowed two files with the same name in one folder: the newest keeps the name, and the others get the first eight characters of their id added, for example `notes (8413b4b6).txt`. Nothing is merged or removed.

## From milestone 01 or 02

Those databases have no migration history. Follow the same steps with their folder and volumes (the project of milestone 01 is called `vaultora`), and run this before step 5. The number is the milestone you come from:

```powershell
docker compose --project-directory .milestones/m05 run --rm migrate python -m app.migrate --adopt 2
```

Without it the start stops with `This database has tables but no history`, and nothing is changed. Automated tests cover the database part of these paths. The full copy was rehearsed from each milestone to the next one, from 02 to 05.
