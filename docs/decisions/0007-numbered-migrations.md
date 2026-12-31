# 7. Numbered SQL files and a small runner for schema changes

Date: 2026-12-31. Status: accepted.

## Context

Until version 0.2 the tables were created by scripts that PostgreSQL runs once, on an empty volume. An existing database would never receive a new column. From now on a release must be able to change a database that already holds files.

## Options

1. **Keep the first-run scripts** and ask users to start again with an empty volume. That loses their files.
2. **Alembic.** The usual tool for Python. It can write migrations by comparing SQLAlchemy models with the database. This project has no models: it writes SQL by hand.
3. **Flyway or a similar tool.** It does what we need, with one more image to pin, pull and learn.
4. **Numbered SQL files and a runner of about 100 lines.** We own its mistakes.

## Decision

Option 4. A one-shot container runs before the API and applies what is missing. Each file and its history row commit in one transaction. The history stores the SHA-256 of every file.

## Consequences

- The API and the worker refuse to start on a schema they were not written for.
- An edited old migration, a gap in the numbers and a database that is newer than the code are refused.
- Tables without a history are never touched automatically. A person must say `--adopt 2`, after a backup.
- Only the one-shot container knows the admin password.
- There are no "down" migrations. Going back means restoring the backup. A script that drops a new column would also drop the data written since.
- A statement that cannot run inside a transaction, such as `CREATE INDEX CONCURRENTLY`, is not supported. Building the index on 200,000 rows took 0.12 seconds here, so blocking writes for that long is acceptable.

Revisit when several people write migrations at the same time, or when a table is too large to lock.
