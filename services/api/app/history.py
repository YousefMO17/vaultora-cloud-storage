"""The versions of one file: read them, bring one back."""

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import class_row

from .database import Database
from .errors import AlreadyCurrent, FileNotFound, InvalidCursor, VersionNotFound
from .folders import lock_tree
from .metadata import FileRecord, add_version, read_file
from .paging import Page, decode_cursor, make_page

log = logging.getLogger("vaultora")


@dataclass(frozen=True)
class Version:
    number: int
    size_bytes: int
    sha256: str
    created_at: datetime
    replaced_at: datetime | None
    restored_from: int | None


class HistoryStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list(self, owner_id: UUID, file_id: UUID, cursor: str | None, limit: int) -> Page[Version]:
        """Newest first. Numbers only grow, so a number is a position."""
        try:
            below = int(decode_cursor(cursor, 1)[0]) if cursor else None
        except ValueError as exc:
            raise InvalidCursor("This cursor is not valid. Start from the first page.") from exc
        with self._database.transaction() as conn:
            _current_version(conn, owner_id, file_id)
            rows = (
                conn.cursor(row_factory=class_row(Version))
                .execute(
                    """
                    SELECT number, size_bytes, sha256, created_at, replaced_at, restored_from
                    FROM versions
                    WHERE file_id = %(file)s AND number < coalesce(%(below)s::numeric, 'infinity')
                    ORDER BY number DESC
                    LIMIT %(limit)s
                    """,
                    {"file": file_id, "below": below, "limit": limit + 1},
                )
                .fetchall()
            )
        return make_page(rows, limit, lambda version: [str(version.number)])

    def restore(self, owner_id: UUID, file_id: UUID, number: int) -> FileRecord:
        """Make old bytes current again as a NEW version. Nothing in between is lost."""
        with self._database.transaction() as conn:
            lock_tree(conn, owner_id)
            # This second lock keeps retention away from the bytes while we read their row.
            current = _current_version(conn, owner_id, file_id, lock=True)
            if number == current:
                raise AlreadyCurrent("This version is already the current one.")
            old = conn.execute(
                """
                SELECT object_key, size_bytes, sha256, content_type FROM versions
                WHERE file_id = %s AND number = %s
                """,
                (file_id, number),
            ).fetchone()
            if old is None:
                raise VersionNotFound("This version does not exist. It may have expired.")
            conn.execute(
                "UPDATE files SET current_version = %s WHERE id = %s", (current + 1, file_id)
            )
            add_version(conn, file_id, current + 1, *old, restored_from=number)
            record = read_file(conn, file_id)
        log.info("version_restored", extra={"file_id": str(file_id), "version": record.version})
        return record


def _current_version(
    conn: psycopg.Connection, owner_id: UUID, file_id: UUID, lock: bool = False
) -> int:
    row = conn.execute(
        f"""
        SELECT current_version FROM files
        WHERE id = %s AND owner_id = %s AND deleted_at IS NULL {"FOR UPDATE" if lock else ""}
        """,  # noqa: S608
        (file_id, owner_id),
    ).fetchone()
    if row is None:
        raise FileNotFound("No file has this id.")
    return row[0]
