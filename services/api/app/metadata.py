"""PostgreSQL access: one row of metadata per stored file."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import class_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .errors import DependencyUnavailable


@dataclass(frozen=True)
class FileRecord:
    id: UUID
    original_name: str
    object_key: str
    size_bytes: int
    sha256: str
    content_type: str
    created_at: datetime


class MetadataStore:
    def __init__(self, database_url: str) -> None:
        self._pool = ConnectionPool(
            database_url,
            min_size=1,
            max_size=5,
            timeout=3,
            # Give up on a dead server quickly. The next request starts a fresh
            # attempt, instead of waiting for an exponentially growing backoff.
            reconnect_timeout=5,
            kwargs={"connect_timeout": 3, "row_factory": class_row(FileRecord)},
            check=ConnectionPool.check_connection,
            open=False,
        )

    def open(self) -> None:
        self._pool.open()

    def close(self) -> None:
        self._pool.close()

    def insert(
        self,
        *,
        file_id: UUID,
        original_name: str,
        object_key: str,
        size_bytes: int,
        sha256: str,
        content_type: str,
    ) -> FileRecord:
        """Insert one row. Leaving the `with` block commits the transaction."""
        try:
            with self._pool.connection() as conn:
                return conn.execute(
                    """
                    INSERT INTO files
                        (id, original_name, object_key, size_bytes, sha256, content_type)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id, original_name, object_key, size_bytes, sha256,
                              content_type, created_at
                    """,
                    (file_id, original_name, object_key, size_bytes, sha256, content_type),
                ).fetchone()
        except (psycopg.OperationalError, PoolTimeout) as exc:
            raise DependencyUnavailable("The metadata database is unavailable.") from exc

    def get(self, file_id: UUID) -> FileRecord | None:
        try:
            with self._pool.connection() as conn:
                return conn.execute(
                    """
                    SELECT id, original_name, object_key, size_bytes, sha256,
                           content_type, created_at
                    FROM files
                    WHERE id = %s
                    """,
                    (file_id,),
                ).fetchone()
        except (psycopg.OperationalError, PoolTimeout) as exc:
            raise DependencyUnavailable("The metadata database is unavailable.") from exc

    def list_recent(self, limit: int = 100) -> list[FileRecord]:
        try:
            with self._pool.connection() as conn:
                return conn.execute(
                    """
                    SELECT id, original_name, object_key, size_bytes, sha256,
                           content_type, created_at
                    FROM files
                    ORDER BY created_at DESC, id
                    LIMIT %s
                    """,
                    (limit,),
                ).fetchall()
        except (psycopg.OperationalError, PoolTimeout) as exc:
            raise DependencyUnavailable("The metadata database is unavailable.") from exc

    def ping(self) -> None:
        """Prove that the files table answers, not only that the port is open."""
        self.list_recent(limit=1)
