"""The files table: one row of metadata per stored file, always read through its owner."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg import Connection
from psycopg.rows import class_row

from .database import Database
from .errors import FileNotFound, FolderNotFound, InvalidCursor
from .folders import equals
from .paging import Page, decode_cursor, make_page

COLUMNS = """
    id, owner_id, folder_id, original_name, object_key, size_bytes, sha256,
    content_type, created_at
"""


@dataclass(frozen=True)
class FileRecord:
    id: UUID
    owner_id: UUID
    folder_id: UUID | None
    original_name: str
    object_key: str
    size_bytes: int
    sha256: str
    content_type: str
    created_at: datetime


def _files(conn: Connection):
    return conn.cursor(row_factory=class_row(FileRecord))


def insert_file(
    conn: Connection,
    *,
    file_id: UUID,
    owner_id: UUID,
    folder_id: UUID | None,
    original_name: str,
    object_key: str,
    size_bytes: int,
    sha256: str,
    content_type: str,
) -> FileRecord:
    """Insert one row in the caller's transaction."""
    return (
        _files(conn)
        .execute(
            f"""
            INSERT INTO files
                (id, owner_id, folder_id, original_name, object_key, size_bytes, sha256,
                 content_type)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {COLUMNS}
            """,  # noqa: S608
            (
                file_id, owner_id, folder_id, original_name, object_key, size_bytes, sha256,
                content_type,
            ),
        )
        .fetchone()
    )  # fmt: skip


def listing(folder_id: UUID | None, continued: bool) -> str:
    """The query behind one page of files.

    Every row here has the same folder_id, so sorting by it first changes nothing for the
    reader. PostgreSQL needs it: without it, `folder_id IS NULL` does not match the order of
    the index, and the top level would be read and sorted completely for every page.
    """
    below = "AND (created_at, id) < (%(at)s, %(id)s)" if continued else ""
    return f"""
        SELECT {COLUMNS}
        FROM files
        WHERE owner_id = %(owner)s AND {equals("folder_id", folder_id)} {below}
        ORDER BY folder_id, created_at DESC, id DESC
        LIMIT %(limit)s
        """  # noqa: S608


class MetadataStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def insert(self, **values) -> FileRecord:
        """Insert one row in a transaction of its own."""
        try:
            with self._database.transaction() as conn:
                return insert_file(conn, **values)
        except psycopg.errors.ForeignKeyViolation as exc:
            # The folder was deleted while the bytes were on their way.
            raise FolderNotFound("No folder has this id.") from exc

    def get(self, owner_id: UUID, file_id: UUID) -> FileRecord | None:
        with self._database.transaction() as conn:
            return (
                _files(conn)
                .execute(
                    f"SELECT {COLUMNS} FROM files WHERE id = %s AND owner_id = %s",  # noqa: S608
                    (file_id, owner_id),
                )
                .fetchone()
            )

    def list_folder(
        self, owner_id: UUID, folder_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[FileRecord]:
        """The files of one folder, newest first. A cursor continues below its row."""
        values = {"owner": owner_id, "value": folder_id, "limit": limit + 1}
        if cursor:
            created_at, last_id = decode_cursor(cursor, 2)
            try:
                values |= {"at": datetime.fromisoformat(created_at), "id": UUID(last_id)}
            except ValueError as exc:
                raise InvalidCursor("This cursor is not valid. Start from the first page.") from exc
        with self._database.transaction() as conn:
            rows = _files(conn).execute(listing(folder_id, bool(cursor)), values).fetchall()
        return make_page(rows, limit, lambda file: [file.created_at.isoformat(), str(file.id)])

    def change(self, owner_id: UUID, file_id: UUID, changes: dict) -> FileRecord:
        """Rename, move, or both. The bytes and their key are not involved."""
        columns = [name for name in ("original_name", "folder_id") if name in changes]
        # Only the two names above can reach the statement. Values never do.
        assignments = ", ".join(f"{name} = %({name})s" for name in columns)
        try:
            with self._database.transaction() as conn:
                record = (
                    _files(conn)
                    .execute(
                        f"""
                        UPDATE files SET {assignments}
                        WHERE id = %(id)s AND owner_id = %(owner)s
                        RETURNING {COLUMNS}
                        """,  # noqa: S608
                        changes | {"id": file_id, "owner": owner_id},
                    )
                    .fetchone()
                )
        except psycopg.errors.ForeignKeyViolation as exc:
            raise FolderNotFound("No folder has this id.") from exc
        if record is None:
            raise FileNotFound("No file has this id.")
        return record

    def references(self) -> dict[str, int | None]:
        """Every object key the database expects, with its size, or None for an upload.

        One statement sees one moment. With two, an upload that finishes in
        between would be missing from both answers.
        """
        with self._database.transaction() as conn:
            rows = conn.execute(REFERENCES).fetchall()
        return dict(rows)

    def is_referenced(self, object_key: str) -> bool:
        with self._database.transaction() as conn:
            return (
                conn.execute(
                    f"SELECT 1 FROM ({REFERENCES}) AS known WHERE key = %s",  # noqa: S608
                    (object_key,),
                ).fetchone()
                is not None
            )

    def ping(self) -> None:
        """Prove that the files table answers, not only that the port is open."""
        with self._database.transaction() as conn:
            conn.execute("SELECT 1 FROM files LIMIT 1")


# Object keys that must not be touched: the bytes of files, and the bytes of
# uploads that are unfinished or that the worker has not cleared yet.
REFERENCES = """
    SELECT object_key AS key, size_bytes AS size FROM files
    UNION ALL
    SELECT 'files/' || id, NULL FROM uploads WHERE NOT storage_cleared
"""
