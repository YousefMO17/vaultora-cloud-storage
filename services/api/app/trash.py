"""Deleting files in two steps: hide them now, remove them later."""

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import class_row

from .database import Database
from .errors import (
    FileNotFound,
    FolderNotEmpty,
    FolderNotFound,
    InvalidCursor,
    VersionChanged,
)
from .folders import check_name, lock_tree, path_of
from .metadata import CURRENT, FileRecord, explained, read_file
from .paging import Page, decode_cursor, make_page
from .retention import forget_files

log = logging.getLogger("vaultora")


@dataclass(frozen=True)
class TrashedFile:
    id: UUID
    original_name: str
    size_bytes: int
    deleted_at: datetime
    deleted_path: list[str]


def trash_file(
    conn: psycopg.Connection, owner_id: UUID, file_id: UUID, version: int | None = None
) -> None:
    """The caller holds the lock of the tree. With a version: not if a newer one has arrived."""
    row = conn.execute(
        """
        SELECT folder_id, current_version FROM files
        WHERE id = %s AND owner_id = %s AND deleted_at IS NULL
        """,
        (file_id, owner_id),
    ).fetchone()
    if row is None:
        raise FileNotFound("No file has this id.")
    folder_id, current = row
    if version is not None and version != current:
        raise VersionChanged(f"This file is at version {current} now. It was not deleted.")
    path = [folder.name for folder in path_of(conn, owner_id, folder_id)] if folder_id else []
    conn.execute(
        """
        UPDATE files SET deleted_at = now(), deleted_from = folder_id,
                         deleted_path = %s, folder_id = NULL
        WHERE id = %s
        """,
        (path, file_id),
    )


class TrashStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def put_file(self, owner_id: UUID, file_id: UUID, version: int | None = None) -> None:
        with self._database.transaction() as conn:
            lock_tree(conn, owner_id)  # The folder keeps its place while we note its path.
            trash_file(conn, owner_id, file_id, version)
        log.info("file_trashed", extra={"file_id": str(file_id)})

    def put_folder(self, owner_id: UUID, folder_id: UUID) -> int:
        """Delete a folder with everything below it. Its files wait in the trash."""
        try:
            with self._database.transaction() as conn:
                lock_tree(conn, owner_id)
                path = [folder.name for folder in path_of(conn, owner_id, folder_id)]
                values = {"top": folder_id, "path": path}
                trashed = conn.execute(
                    BELOW  # noqa: S608
                    + """
                    UPDATE files SET deleted_at = now(), deleted_from = folder_id,
                                     deleted_path = below.path, folder_id = NULL
                    FROM below WHERE files.folder_id = below.id
                    """,
                    values,
                ).rowcount
                conn.execute(
                    BELOW + "DELETE FROM folders WHERE id IN (SELECT id FROM below)",  # noqa: S608
                    values,
                )
        except psycopg.errors.ForeignKeyViolation as exc:
            # A small upload finished between the two statements. Nothing has changed.
            raise FolderNotEmpty("A file has just arrived in this folder. Try again.") from exc
        log.info("folder_trashed", extra={"folder_id": str(folder_id), "result": trashed})
        return trashed

    def list(self, owner_id: UUID, cursor: str | None, limit: int) -> Page[TrashedFile]:
        """The most recently deleted first."""
        values = {"owner": owner_id, "limit": limit + 1}
        if cursor:
            deleted_at, last_id = decode_cursor(cursor, 2)
            try:
                values |= {"at": datetime.fromisoformat(deleted_at), "id": UUID(last_id)}
            except ValueError as exc:
                raise InvalidCursor("This cursor is not valid. Start from the first page.") from exc
        below = "AND (f.deleted_at, f.id) < (%(at)s, %(id)s)" if cursor else ""
        with self._database.transaction() as conn:
            rows = (
                conn.cursor(row_factory=class_row(TrashedFile))
                .execute(
                    f"""
                    SELECT f.id, f.original_name, v.size_bytes, f.deleted_at, f.deleted_path
                    FROM {CURRENT}
                    WHERE f.owner_id = %(owner)s AND f.deleted_at IS NOT NULL {below}
                    ORDER BY f.deleted_at DESC, f.id DESC
                    LIMIT %(limit)s
                    """,  # noqa: S608
                    values,
                )
                .fetchall()
            )
        return make_page(rows, limit, lambda file: [file.deleted_at.isoformat(), str(file.id)])

    def restore(self, owner_id: UUID, file_id: UUID, new_name: str | None) -> FileRecord:
        """Back to where it was. Folders that are gone are created again, or nothing happens."""
        name = check_name(new_name) if new_name is not None else None
        with explained(), self._database.transaction() as conn:
            lock_tree(conn, owner_id)
            row = conn.execute(
                """
                SELECT deleted_from, deleted_path FROM files
                WHERE id = %s AND owner_id = %s AND deleted_at IS NOT NULL
                FOR UPDATE
                """,
                (file_id, owner_id),
            ).fetchone()
            if row is None:
                raise FileNotFound("The trash holds no file with this id.")
            conn.execute(
                """
                UPDATE files SET deleted_at = NULL, deleted_from = NULL, deleted_path = NULL,
                                 folder_id = %s, original_name = coalesce(%s, original_name)
                WHERE id = %s
                """,
                (_folder_for(conn, owner_id, *row), name, file_id),
            )
            record = read_file(conn, file_id)
        log.info("file_untrashed", extra={"file_id": str(file_id)})
        return record

    def forget(self, owner_id: UUID, file_id: UUID) -> None:
        """Delete for good. From here on, only a backup can bring the file back."""
        with self._database.transaction() as conn:
            row = conn.execute(
                """
                SELECT id FROM files
                WHERE id = %s AND owner_id = %s AND deleted_at IS NOT NULL
                FOR UPDATE
                """,
                (file_id, owner_id),
            ).fetchone()
            if row is None:
                raise FileNotFound("The trash holds no file with this id.")
            forget_files(conn, [file_id])
        log.info("file_forgotten", extra={"file_id": str(file_id)})


# The folder %(top)s and every folder below it, each with the names on the way to it.
BELOW = """
    WITH RECURSIVE below AS (
        SELECT id, %(path)s::text[] AS path FROM folders WHERE id = %(top)s
        UNION ALL
        SELECT f.id, below.path || f.name FROM folders f JOIN below ON f.parent_id = below.id
    )
"""


def _folder_for(
    conn: psycopg.Connection, owner_id: UUID, folder_id: UUID | None, path: list[str]
) -> UUID | None:
    """The original folder, wherever it is now. Otherwise the same path, created as needed."""
    if folder_id is not None:
        try:
            return path_of(conn, owner_id, folder_id)[-1].id
        except FolderNotFound:
            pass
    parent_id = None
    for name in path:
        # DO UPDATE changes nothing here. It makes RETURNING answer for an existing row too.
        parent_id = conn.execute(
            """
            INSERT INTO folders (id, owner_id, parent_id, name) VALUES (%s, %s, %s, %s)
            ON CONFLICT (owner_id, parent_id, name) DO UPDATE SET name = EXCLUDED.name
            RETURNING id
            """,
            (uuid4(), owner_id, parent_id, name),
        ).fetchone()[0]
    return parent_id
