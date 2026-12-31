"""What is old enough leaves for good: rows first, then the bytes nobody needs any more."""

import logging
from uuid import UUID

import psycopg

from .database import Database
from .objects import ObjectStore

log = logging.getLogger("vaultora")

BATCH = 500  # Rows per transaction. A long transaction would block other work.
OPERATION_KEEP_DAYS = 30  # How long a client may take to ask whether its request was done.
MOST_BATCHES = 10  # Per step and round. The rest waits, and the worker's heartbeat stays fresh.


def forget_files(conn: psycopg.Connection, file_ids: list[UUID]) -> None:
    """Remove files with all their versions. The caller holds a lock on each file."""
    rows = conn.execute(
        "DELETE FROM versions WHERE file_id = ANY(%s) RETURNING object_key", (file_ids,)
    ).fetchall()
    conn.execute("DELETE FROM files WHERE id = ANY(%s)", (file_ids,))
    _release(conn, [row[0] for row in rows])


def _release(conn: psycopg.Connection, keys: list[str]) -> None:
    """Ask the worker to delete these objects, except bytes that another version still uses."""
    conn.execute(
        """
        INSERT INTO object_deletions (object_key)
        SELECT DISTINCT key FROM unnest(%s::text[]) AS key
        WHERE NOT EXISTS (SELECT 1 FROM versions WHERE object_key = key)
        ON CONFLICT DO NOTHING
        """,
        (keys,),
    )


class Retention:
    def __init__(
        self,
        database: Database,
        objects: ObjectStore,
        *,
        version_keep_seconds: int,
        trash_keep_seconds: int,
    ) -> None:
        self._database = database
        self._objects = objects
        self._version_keep_seconds = version_keep_seconds
        self._trash_keep_seconds = trash_keep_seconds

    def run(self) -> dict[str, int]:
        """One round. Every step is safe to repeat and safe to interrupt."""
        return {
            "versions_expired": self._repeat(self._expire_versions),
            "trash_expired": self._repeat(self._expire_trash),
            "operations_expired": self._repeat(self._expire_operations),
            "objects_deleted": self._repeat(self._delete_objects),
        }

    @staticmethod
    def _repeat(step) -> int:
        """Batch after batch, until one comes back smaller than it could be."""
        total = 0
        for _ in range(MOST_BATCHES):
            done = step()
            total += done
            if done < BATCH:
                break
        return total

    def _expire_versions(self) -> int:
        """Old versions whose time is over. The current version has no replaced_at."""
        with self._database.transaction() as conn:
            # Lock the file first, like a restore does. A file that is busy now waits a round.
            old = conn.execute(
                """
                SELECT v.file_id, v.number FROM versions v JOIN files f ON f.id = v.file_id
                WHERE v.replaced_at < now() - make_interval(secs => %s)
                ORDER BY v.replaced_at LIMIT %s
                FOR UPDATE OF f SKIP LOCKED
                """,
                (self._version_keep_seconds, BATCH),
            ).fetchall()
            rows = conn.execute(
                """
                DELETE FROM versions v
                USING unnest(%s::uuid[], %s::integer[]) AS old (file_id, number)
                WHERE v.file_id = old.file_id AND v.number = old.number
                RETURNING v.object_key
                """,
                ([row[0] for row in old], [row[1] for row in old]),
            ).fetchall()
            _release(conn, [row[0] for row in rows])
        return len(rows)

    def _expire_trash(self) -> int:
        with self._database.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id FROM files
                WHERE deleted_at < now() - make_interval(secs => %s)
                ORDER BY deleted_at LIMIT %s
                FOR UPDATE SKIP LOCKED
                """,
                (self._trash_keep_seconds, BATCH),
            ).fetchall()
            forget_files(conn, [row[0] for row in rows])
        return len(rows)

    def _expire_operations(self) -> int:
        with self._database.transaction() as conn:
            return conn.execute(
                """
                DELETE FROM operations WHERE (owner_id, id) IN (
                    SELECT owner_id, id FROM operations
                    WHERE created_at < now() - make_interval(days => %s)
                    ORDER BY created_at LIMIT %s
                )
                """,
                (OPERATION_KEEP_DAYS, BATCH),
            ).rowcount

    def _delete_objects(self) -> int:
        """Object first, note second. After a crash in between, deleting again is harmless."""
        with self._database.transaction() as conn:
            rows = conn.execute(
                # Deleting bytes cannot be undone, so ask one last time whether they are in use.
                """
                SELECT object_key FROM object_deletions d
                WHERE NOT EXISTS (SELECT 1 FROM versions v WHERE v.object_key = d.object_key)
                ORDER BY requested_at LIMIT %s
                """,
                (BATCH,),
            ).fetchall()
        for (key,) in rows:
            self._objects.delete(key)
            with self._database.transaction() as conn:
                conn.execute("DELETE FROM object_deletions WHERE object_key = %s", (key,))
            log.info("object_deleted", extra={"object_key": key})
        return len(rows)
