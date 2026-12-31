"""The files table: one row of metadata per stored file."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg import Connection
from psycopg.rows import class_row

from .database import Database


@dataclass(frozen=True)
class FileRecord:
    id: UUID
    original_name: str
    object_key: str
    size_bytes: int
    sha256: str
    content_type: str
    created_at: datetime


def insert_file(
    conn: Connection,
    *,
    file_id: UUID,
    original_name: str,
    object_key: str,
    size_bytes: int,
    sha256: str,
    content_type: str,
) -> FileRecord:
    """Insert one row in the caller's transaction."""
    return (
        conn.cursor(row_factory=class_row(FileRecord))
        .execute(
            """
            INSERT INTO files
                (id, original_name, object_key, size_bytes, sha256, content_type)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, original_name, object_key, size_bytes, sha256,
                      content_type, created_at
            """,
            (file_id, original_name, object_key, size_bytes, sha256, content_type),
        )
        .fetchone()
    )


class MetadataStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def insert(self, **values) -> FileRecord:
        """Insert one row in a transaction of its own."""
        with self._database.transaction() as conn:
            return insert_file(conn, **values)

    def get(self, file_id: UUID) -> FileRecord | None:
        with self._database.transaction() as conn:
            return (
                conn.cursor(row_factory=class_row(FileRecord))
                .execute(
                    """
                    SELECT id, original_name, object_key, size_bytes, sha256,
                           content_type, created_at
                    FROM files
                    WHERE id = %s
                    """,
                    (file_id,),
                )
                .fetchone()
            )

    def list_recent(self, limit: int = 100) -> list[FileRecord]:
        with self._database.transaction() as conn:
            return (
                conn.cursor(row_factory=class_row(FileRecord))
                .execute(
                    """
                    SELECT id, original_name, object_key, size_bytes, sha256,
                           content_type, created_at
                    FROM files
                    ORDER BY created_at DESC, id
                    LIMIT %s
                    """,
                    (limit,),
                )
                .fetchall()
            )

    def ping(self) -> None:
        """Prove that the files table answers, not only that the port is open."""
        self.list_recent(limit=1)
