"""Bring the database schema up to date: python -m app.migrate [--help]"""

import argparse
import hashlib
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg

from .database import Database
from .errors import SchemaMismatch
from .observability import configure_logging

FOLDER = Path(__file__).resolve().parent.parent / "migrations"
# Any fixed number works. Two runners that ask for the same number take turns.
LOCK = 20_260_103

log = logging.getLogger("vaultora")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


def load(folder: Path = FOLDER) -> list[Migration]:
    """Read 0001_name.sql, 0002_name.sql, … and refuse gaps and duplicates."""
    found = []
    for path in sorted(folder.glob("*.sql")):
        number, _, name = path.stem.partition("_")
        # read_text turns Windows line endings into \n, so the hash is the same everywhere.
        found.append(Migration(int(number), name, path.read_text("utf-8")))
    if [migration.version for migration in found] != list(range(1, len(found) + 1)):
        raise SchemaMismatch("Migration files must be numbered 1, 2, 3, … without gaps.")
    return found


def pending(files: list[Migration], applied: dict[int, str]) -> list[Migration]:
    """What still has to run. Refuse a history that does not match the files."""
    if applied.keys() - {migration.version for migration in files}:
        raise SchemaMismatch("The database is newer than this code. Use the matching release.")
    for migration in files:
        if applied.get(migration.version, migration.sha256) != migration.sha256:
            raise SchemaMismatch(
                f"Migration {migration.version} was edited after it ran. Add a new one instead."
            )
    return [migration for migration in files if migration.version not in applied]


def migrate(conn: psycopg.Connection, files: list[Migration], adopt: int = 0) -> list[int]:
    """Run every pending migration, each in its own transaction. `conn` is in autocommit mode."""
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
    try:
        with conn.transaction():
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version    integer     PRIMARY KEY,
                    name       text        NOT NULL,
                    sha256     text        NOT NULL,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute("GRANT SELECT ON schema_migrations TO vaultora_app")
        applied = dict(conn.execute("SELECT version, sha256 FROM schema_migrations").fetchall())
        if not applied:
            has_tables = conn.execute("SELECT to_regclass('files') IS NOT NULL").fetchone()[0]
            if has_tables != bool(adopt):
                raise SchemaMismatch(
                    "This database has tables but no history. If it belongs to version 0.2, "
                    "back it up, then run once with --adopt 2."
                    if has_tables
                    else "There is nothing to adopt: this database is empty."
                )
            with conn.transaction():
                for migration in files[:adopt]:
                    _record(conn, migration)
                    applied[migration.version] = migration.sha256
                    log.info("migration_adopted", extra={"result": migration.version})
        ran = []
        for migration in pending(files, applied):
            # The change and its record commit together, or neither does.
            with conn.transaction():
                conn.execute(migration.sql)
                _record(conn, migration)
            log.info("migration_applied", extra={"result": migration.version})
            ran.append(migration.version)
        return ran
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))


def _record(conn: psycopg.Connection, migration: Migration) -> None:
    conn.execute(
        "INSERT INTO schema_migrations (version, name, sha256) VALUES (%s, %s, %s)",
        (migration.version, migration.name, migration.sha256),
    )


def require_current_schema(database: Database) -> None:
    """Refuse to start on a schema this code was not written for."""
    try:
        with database.transaction() as conn:
            rows = conn.execute("SELECT version, sha256 FROM schema_migrations").fetchall()
    except psycopg.errors.UndefinedTable as exc:
        raise SchemaMismatch("The database has no migration history. Run the migrations.") from exc
    if waiting := pending(load(), dict(rows)):
        raise SchemaMismatch(f"{len(waiting)} migration(s) have not run yet.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true", help="show the history, change nothing")
    parser.add_argument("--adopt", type=int, default=0, metavar="N", help="record 1..N as done")
    parser.add_argument("--target", type=int, metavar="N", help="stop after migration N")
    options = parser.parse_args()
    configure_logging()
    try:
        with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"], autocommit=True) as conn:
            if options.status:
                for row in conn.execute(
                    "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
                ):
                    print(f"{row[0]:04}  {row[1]:<20}  {row[2]:%Y-%m-%d %H:%M:%S}")
                return 0
            ran = migrate(conn, load()[: options.target], options.adopt)
    except SchemaMismatch as exc:
        log.error("migration_refused", extra={"result": exc.message})
        return 1
    log.info("schema_ready", extra={"result": {"ran": ran}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
