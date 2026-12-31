"""The uploads and upload_parts tables: what has arrived so far."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from psycopg import Connection
from psycopg.rows import class_row

from .database import Database
from .errors import UploadClosed, UploadIncomplete, UploadNotFound
from .folders import explained, lock_tree
from .metadata import Base, publish

SELECT_UPLOAD = """
    SELECT id, owner_id, folder_id, original_name, content_type, size_bytes, part_bytes,
           storage_upload_id, status, bytes_received, storage_cleared, created_at, updated_at,
           base, device
    FROM uploads
"""


@dataclass(frozen=True)
class Part:
    number: int
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class UploadRecord:
    id: UUID
    owner_id: UUID
    folder_id: UUID | None
    original_name: str
    content_type: str
    size_bytes: int
    part_bytes: int
    storage_upload_id: str
    status: str
    bytes_received: int
    storage_cleared: bool
    created_at: datetime
    updated_at: datetime
    base: str | None
    device: str
    parts: tuple[Part, ...] = ()

    @property
    def object_key(self) -> str:
        return f"files/{self.id}"

    @property
    def part_count(self) -> int:
        """Round up: 17 MiB in 8 MiB parts needs 3 parts, not 2."""
        return -(-self.size_bytes // self.part_bytes)

    def part_size(self, number: int) -> int:
        """Every part is full, except the last one, which holds the rest."""
        if number < self.part_count:
            return self.part_bytes
        return self.size_bytes - self.part_bytes * (self.part_count - 1)

    def missing_parts(self) -> list[int]:
        arrived = {part.number for part in self.parts}
        return [number for number in range(1, self.part_count + 1) if number not in arrived]


def _uploads(conn: Connection):
    return conn.cursor(row_factory=class_row(UploadRecord))


def _parts(conn: Connection, upload_id: UUID) -> tuple[Part, ...]:
    rows = conn.cursor(row_factory=class_row(Part)).execute(
        "SELECT number, size_bytes, sha256 FROM upload_parts WHERE upload_id = %s ORDER BY number",
        (upload_id,),
    )
    return tuple(rows)


class UploadStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def create(
        self,
        *,
        upload_id: UUID,
        owner_id: UUID,
        folder_id: UUID | None,
        original_name: str,
        content_type: str,
        size_bytes: int,
        part_bytes: int,
        storage_upload_id: str,
        base: str | None,
        device: str,
    ) -> None:
        with explained(), self._database.transaction() as conn:
            conn.execute(
                """
                INSERT INTO uploads
                    (id, owner_id, folder_id, original_name, content_type, size_bytes,
                     part_bytes, storage_upload_id, base, device)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    upload_id, owner_id, folder_id, original_name, content_type, size_bytes,
                    part_bytes, storage_upload_id, base, device,
                ),
            )  # fmt: skip

    def get(self, upload_id: UUID) -> UploadRecord:
        with self._database.transaction() as conn:
            row = _uploads(conn).execute(SELECT_UPLOAD + "WHERE id = %s", (upload_id,)).fetchone()
            if row is None:
                raise UploadNotFound("No upload has this id.")
            return replace(row, parts=_parts(conn, upload_id))

    def list_unfinished(self, owner_id: UUID, limit: int = 50) -> list[UploadRecord]:
        """Two queries, however many uploads there are."""
        with self._database.transaction() as conn:
            rows = (
                _uploads(conn)
                .execute(
                    SELECT_UPLOAD
                    + """
                    WHERE owner_id = %s AND status IN ('open', 'completing')
                    ORDER BY updated_at DESC
                    LIMIT %s
                    """,
                    (owner_id, limit),
                )
                .fetchall()
            )
            parts = defaultdict(list)
            for upload_id, *part in conn.execute(
                """
                SELECT upload_id, number, size_bytes, sha256 FROM upload_parts
                WHERE upload_id = ANY(%s) ORDER BY number
                """,
                ([row.id for row in rows],),
            ):
                parts[upload_id].append(Part(*part))
            return [replace(row, parts=tuple(parts[row.id])) for row in rows]

    def record_part(self, upload_id: UUID, part: Part) -> None:
        """Remember a stored part, unless the upload was closed in the meantime."""
        with self._database.transaction() as conn:
            still_open = conn.execute(
                """
                UPDATE uploads
                SET bytes_received = bytes_received + %s, updated_at = now()
                WHERE id = %s AND status = 'open'
                """,
                (part.size_bytes, upload_id),
            ).rowcount
            if not still_open:
                raise UploadClosed("This upload no longer accepts parts.")
            conn.execute(
                """
                INSERT INTO upload_parts (upload_id, number, size_bytes, sha256)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (upload_id, number)
                DO UPDATE SET size_bytes = EXCLUDED.size_bytes, sha256 = EXCLUDED.sha256
                """,
                (upload_id, part.number, part.size_bytes, part.sha256),
            )

    def begin_completion(self, upload_id: UUID) -> UploadRecord:
        """Move to 'completing', after which no part and no cancel is accepted."""
        with self._database.transaction() as conn:
            row = (
                _uploads(conn)
                .execute(SELECT_UPLOAD + "WHERE id = %s FOR UPDATE", (upload_id,))
                .fetchone()
            )
            if row is None:
                raise UploadNotFound("No upload has this id.")
            upload = replace(row, parts=_parts(conn, upload_id))
            if upload.status == "completed":
                return upload
            if upload.status not in {"open", "completing"}:
                raise UploadClosed(f"This upload is {upload.status}.")
            if missing := upload.missing_parts():
                raise UploadIncomplete(f"{len(missing)} part(s) have not arrived yet.")
            conn.execute(
                "UPDATE uploads SET status = 'completing', updated_at = now() WHERE id = %s",
                (upload_id,),
            )
            return upload

    def finish(self, upload: UploadRecord, sha256: str) -> None:
        """Publish the file and close the upload in ONE transaction."""
        with self._database.transaction() as conn:
            # The folder may have been deleted while the bytes were checked. Keep it
            # still, then use the folder the row names now, not the one we read before.
            lock_tree(conn, upload.owner_id)
            changed = conn.execute(
                """
                UPDATE uploads
                SET status = 'completed', storage_cleared = true, updated_at = now()
                WHERE id = %s AND status = 'completing'
                RETURNING folder_id
                """,
                (upload.id,),
            ).fetchone()
            # No row: another request finished the same upload a moment ago.
            if changed:
                publish(
                    conn,
                    owner_id=upload.owner_id,
                    folder_id=changed[0],
                    original_name=upload.original_name,
                    object_key=upload.object_key,
                    size_bytes=upload.size_bytes,
                    sha256=sha256,
                    content_type=upload.content_type,
                    base=Base.parse(upload.base),
                    device=upload.device,
                )

    def close(self, upload_id: UUID, status: str, allowed: tuple[str, ...]) -> bool:
        """Move to a final state. False when the upload was not in an allowed one."""
        with self._database.transaction() as conn:
            return bool(
                conn.execute(
                    """
                    UPDATE uploads SET status = %s, updated_at = now()
                    WHERE id = %s AND status = ANY(%s)
                    """,
                    (status, upload_id, list(allowed)),
                ).rowcount
            )

    def mark_cleared(self, upload_id: UUID) -> None:
        with self._database.transaction() as conn:
            conn.execute("UPDATE uploads SET storage_cleared = true WHERE id = %s", (upload_id,))

    def expire_idle(self, idle_seconds: int) -> list[UUID]:
        """Close uploads that nobody has touched for a while."""
        with self._database.transaction() as conn:
            rows = conn.execute(
                """
                UPDATE uploads SET status = 'expired', updated_at = now()
                WHERE status = 'open' AND updated_at < now() - make_interval(secs => %s)
                RETURNING id
                """,
                (idle_seconds,),
            )
            return [row[0] for row in rows]

    def stuck_completing(self, idle_seconds: int) -> list[UUID]:
        with self._database.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id FROM uploads
                WHERE status = 'completing' AND updated_at < now() - make_interval(secs => %s)
                """,
                (idle_seconds,),
            )
            return [row[0] for row in rows]

    def uncleared(self) -> list[UploadRecord]:
        """Closed uploads whose parts may still take space."""
        with self._database.transaction() as conn:
            return (
                _uploads(conn)
                .execute(
                    SELECT_UPLOAD
                    + """
                    WHERE status IN ('cancelled', 'expired', 'failed') AND NOT storage_cleared
                    """
                )
                .fetchall()
            )

    def known_storage_ids(self, storage_ids: list[str]) -> set[str]:
        with self._database.transaction() as conn:
            rows = conn.execute(
                "SELECT storage_upload_id FROM uploads WHERE storage_upload_id = ANY(%s)",
                (storage_ids,),
            )
            return {row[0] for row in rows}
