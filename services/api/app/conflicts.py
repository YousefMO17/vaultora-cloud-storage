"""Open conflicts: find them, and end them with an explicit decision."""

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .database import Database
from .errors import ConflictNotFound, VersionChanged
from .folders import lock_tree
from .metadata import COLUMNS, CURRENT, FileRecord, add_version, files_cursor, read_file
from .trash import trash_file

log = logging.getLogger("vaultora")

MOST_SHOWN = 100  # The oldest first. The next ones appear when these are decided.

OPEN = """
    SELECT c.copy_id, c.file_id, c.base_version, c.device, c.created_at
    FROM conflicts c
    JOIN files copy ON copy.id = c.copy_id AND copy.deleted_at IS NULL
    JOIN files original ON original.id = c.file_id AND original.deleted_at IS NULL
    WHERE c.owner_id = %s
"""


@dataclass(frozen=True)
class Conflict:
    """Two files that were one. `id` is the id of the copy."""

    id: UUID
    base_version: int | None
    device: str
    created_at: datetime
    original: FileRecord
    other: FileRecord


class ConflictStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list(self, owner_id: UUID) -> list[Conflict]:
        with self._database.transaction() as conn:
            rows = conn.execute(
                OPEN + "ORDER BY c.created_at, c.copy_id LIMIT %s", (owner_id, MOST_SHOWN)
            ).fetchall()
            ids = [file_id for row in rows for file_id in row[:2]]
            query = f"SELECT {COLUMNS} FROM {CURRENT} WHERE f.id = ANY(%s)"  # noqa: S608
            files = {file.id: file for file in files_cursor(conn).execute(query, (ids,))}
        return [
            Conflict(copy_id, base_version, device, created_at, files[file_id], files[copy_id])
            for copy_id, file_id, base_version, device, created_at in rows
            if copy_id in files and file_id in files
        ]

    def resolve(
        self, owner_id: UUID, copy_id: UUID, keep: str, original_version: int, other_version: int
    ) -> FileRecord:
        """End a conflict. Returns the original, as it is afterwards.

        original: the other one goes to the trash.
        other:    its content becomes the next version of the original, then as above.
        both:     two ordinary files from now on.

        Nothing is thrown away, so every decision can be taken back. And the decision itself
        must not overwrite anything unseen, so it names the two versions it was based on.
        """
        with self._database.transaction() as conn:
            lock_tree(conn, owner_id)
            row = conn.execute(OPEN + "AND c.copy_id = %s", (owner_id, copy_id)).fetchone()
            if row is None:
                raise ConflictNotFound("This conflict is not open any more.")
            original, other = read_file(conn, row[1]), read_file(conn, copy_id)
            if (original.version, other.version) != (original_version, other_version):
                raise VersionChanged("One of the files has changed since. Look at it again.")
            conn.execute("DELETE FROM conflicts WHERE copy_id = %s", (copy_id,))
            if keep == "other":
                conn.execute(
                    "UPDATE files SET current_version = %s WHERE id = %s",
                    (original.version + 1, original.id),
                )
                add_version(
                    conn, original.id, original.version + 1,
                    other.object_key, other.size_bytes, other.sha256, other.content_type,
                )  # fmt: skip
            if keep == "both":
                # The file stays as it is. Touching its row puts it into the change feed, and
                # other pages learn that there is nothing to decide any more.
                conn.execute("UPDATE files SET folder_id = folder_id WHERE id = %s", (copy_id,))
            else:
                # The copy may be in conflict with a copy of its own. That one moves up.
                conn.execute(
                    "UPDATE conflicts SET file_id = %s, base_version = NULL WHERE file_id = %s",
                    (original.id, copy_id),
                )
                trash_file(conn, owner_id, copy_id)
            record = read_file(conn, original.id)
        log.info("conflict_resolved", extra={"file_id": str(copy_id), "result": keep})
        return record
