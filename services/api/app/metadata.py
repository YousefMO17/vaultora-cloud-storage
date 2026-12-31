"""Files and their versions: names and history here, bytes in the object store."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import psycopg
from psycopg import Connection
from psycopg.rows import class_row

from .database import Database
from .errors import (
    FileNotFound,
    FolderNotFound,
    InvalidCursor,
    NameTaken,
    OperationNotFound,
    VersionNotFound,
)
from .folders import equals, lock_tree
from .paging import Page, decode_cursor, make_page


@dataclass(frozen=True)
class FileRecord:
    """A file as seen through one of its versions, normally the current one."""

    id: UUID
    owner_id: UUID
    folder_id: UUID | None
    original_name: str
    created_at: datetime
    version: int
    object_key: str
    size_bytes: int
    sha256: str
    content_type: str
    changed_at: datetime


COLUMNS = """
    f.id, f.owner_id, f.folder_id, f.original_name, f.created_at,
    v.number AS version, v.object_key, v.size_bytes, v.sha256, v.content_type,
    v.created_at AS changed_at
"""
CURRENT = "files f JOIN versions v ON v.file_id = f.id AND v.number = f.current_version"


@contextmanager
def explained() -> Iterator[None]:
    """Turn the database's refusals into answers a user can act on."""
    try:
        yield
    except psycopg.errors.UniqueViolation as exc:
        raise NameTaken("A file with this name already exists here.") from exc
    except psycopg.errors.ForeignKeyViolation as exc:
        # For example: the folder was deleted while the bytes were on their way.
        raise FolderNotFound("No folder has this id.") from exc


def files_cursor(conn: Connection):
    return conn.cursor(row_factory=class_row(FileRecord))


def read_file(conn: Connection, file_id: UUID) -> FileRecord:
    """The current state of a row that the caller has just written."""
    query = f"SELECT {COLUMNS} FROM {CURRENT} WHERE f.id = %s"  # noqa: S608
    return files_cursor(conn).execute(query, (file_id,)).fetchone()


def publish(
    conn: Connection,
    *,
    owner_id: UUID,
    folder_id: UUID | None,
    original_name: str,
    object_key: str,
    size_bytes: int,
    sha256: str,
    content_type: str,
) -> FileRecord:
    """Make stored bytes visible: version 1 of a new file, or the next one of a known name.

    One statement decides which. Two uploads of the same name at the same moment
    queue up on the lock, and both end up in the history.
    """
    file_id, number = conn.execute(
        """
        INSERT INTO files (id, owner_id, folder_id, original_name, current_version)
        VALUES (%s, %s, %s, %s, 1)
        ON CONFLICT (owner_id, folder_id, original_name) WHERE deleted_at IS NULL
        DO UPDATE SET current_version = files.current_version + 1
        RETURNING id, current_version
        """,
        (uuid4(), owner_id, folder_id, original_name),
    ).fetchone()
    add_version(conn, file_id, number, object_key, size_bytes, sha256, content_type)
    return read_file(conn, file_id)


def add_version(
    conn: Connection,
    file_id: UUID,
    number: int,
    object_key: str,
    size_bytes: int,
    sha256: str,
    content_type: str,
    restored_from: int | None = None,
) -> None:
    """Append to the history. The caller has just raised current_version to `number`."""
    conn.execute(
        "UPDATE versions SET replaced_at = now() WHERE file_id = %s AND number = %s",
        (file_id, number - 1),
    )
    conn.execute(
        """
        INSERT INTO versions
            (file_id, number, object_key, size_bytes, sha256, content_type, restored_from)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (file_id, number, object_key, size_bytes, sha256, content_type, restored_from),
    )


def listing(folder_id: UUID | None, continued: bool) -> str:
    """The query behind one page of files.

    Every row here has the same folder_id, so sorting by it first changes nothing for the
    reader. PostgreSQL needs it: without it, `folder_id IS NULL` does not match the order of
    the index, and the top level would be read and sorted completely for every page.

    The order is the age of the file, not of its last version. A new version must not move
    a file to a page that the reader has already left behind.
    """
    below = "AND (f.created_at, f.id) < (%(at)s, %(id)s)" if continued else ""
    return f"""
        SELECT {COLUMNS}
        FROM {CURRENT}
        WHERE f.deleted_at IS NULL
          AND f.owner_id = %(owner)s AND {equals("f.folder_id", folder_id)} {below}
        ORDER BY f.folder_id, f.created_at DESC, f.id DESC
        LIMIT %(limit)s
        """  # noqa: S608


class MetadataStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def publish(self, operation_id: UUID | None = None, **values) -> FileRecord:
        """Publish in a transaction of its own, and at most once per operation id."""
        owner_id = values["owner_id"]
        with explained(), self._database.transaction() as conn:
            lock_tree(conn, owner_id)  # A second copy of the same request waits here.
            if operation_id and (done := _result_of(conn, owner_id, operation_id)):
                return done
            record = publish(conn, **values)
            if operation_id:
                conn.execute(
                    """
                    INSERT INTO operations (owner_id, id, file_id, version)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (owner_id, operation_id, record.id, record.version),
                )
            return record

    def result_of(self, owner_id: UUID, operation_id: UUID) -> FileRecord:
        """What an earlier request with this id has done."""
        with self._database.transaction() as conn:
            record = _result_of(conn, owner_id, operation_id)
        if record is None:
            raise OperationNotFound("No operation with this id was completed.")
        return record

    def get(self, owner_id: UUID, file_id: UUID, version: int | None = None) -> FileRecord:
        """The current version, or an older one. Deleted files are not here, but in the trash."""
        with self._database.transaction() as conn:
            record = (
                files_cursor(conn)
                .execute(
                    f"""
                    SELECT {COLUMNS} FROM files f JOIN versions v ON v.file_id = f.id
                    WHERE f.id = %s AND f.owner_id = %s AND f.deleted_at IS NULL
                      AND v.number = coalesce(%s::integer, f.current_version)
                    """,  # noqa: S608
                    (file_id, owner_id, version),
                )
                .fetchone()
            )
        if record is None and version is not None:
            raise VersionNotFound("This version does not exist. It may have expired.")
        if record is None:
            raise FileNotFound("No file has this id.")
        return record

    def get_by_key(self, object_key: str) -> FileRecord:
        """The version that these bytes were published as. A restored copy has a higher number."""
        with self._database.transaction() as conn:
            record = (
                files_cursor(conn)
                .execute(
                    f"""
                    SELECT {COLUMNS} FROM files f JOIN versions v ON v.file_id = f.id
                    WHERE v.object_key = %s ORDER BY v.number LIMIT 1
                    """,  # noqa: S608
                    (object_key,),
                )
                .fetchone()
            )
        if record is None:
            raise FileNotFound("This file was deleted after its upload.")
        return record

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
            rows = files_cursor(conn).execute(listing(folder_id, bool(cursor)), values).fetchall()
        return make_page(rows, limit, lambda file: [file.created_at.isoformat(), str(file.id)])

    def change(self, owner_id: UUID, file_id: UUID, changes: dict) -> FileRecord:
        """Rename, move, or both. The bytes and their key are not involved."""
        columns = [name for name in ("original_name", "folder_id") if name in changes]
        # Only the two names above can reach the statement. Values never do.
        assignments = ", ".join(f"{name} = %({name})s" for name in columns)
        with explained(), self._database.transaction() as conn:
            lock_tree(conn, owner_id)
            changed = conn.execute(
                f"""
                UPDATE files SET {assignments}
                WHERE id = %(id)s AND owner_id = %(owner)s AND deleted_at IS NULL
                """,  # noqa: S608
                changes | {"id": file_id, "owner": owner_id},
            ).rowcount
            if not changed:
                raise FileNotFound("No file has this id.")
            return read_file(conn, file_id)

    def references(self) -> dict[str, int | None]:
        """Every object key the database expects, with its size, or None for an upload.

        One statement sees one moment. With two, an upload that finishes in
        between would be missing from both answers.
        """
        with self._database.transaction() as conn:
            rows = conn.execute(REFERENCES).fetchall()
        return dict(rows)

    def hashes(self) -> dict[str, str]:
        """The SHA-256 that the bytes under each key must have."""
        with self._database.transaction() as conn:
            return dict(conn.execute("SELECT object_key, sha256 FROM versions").fetchall())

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


def _result_of(conn: Connection, owner_id: UUID, operation_id: UUID) -> FileRecord | None:
    """The version that this operation made, even when newer ones have replaced it."""
    return (
        files_cursor(conn)
        .execute(
            f"""
            SELECT {COLUMNS} FROM operations o
            JOIN files f ON f.id = o.file_id
            JOIN versions v ON v.file_id = o.file_id AND v.number = o.version
            WHERE o.owner_id = %s AND o.id = %s
            """,  # noqa: S608
            (owner_id, operation_id),
        )
        .fetchone()
    )


# Object keys that must not be touched: the bytes of versions, the bytes of uploads
# that are unfinished or not cleared yet, and bytes the worker is about to delete.
REFERENCES = """
    SELECT object_key AS key, size_bytes AS size FROM versions
    UNION ALL
    SELECT 'files/' || id, NULL FROM uploads WHERE NOT storage_cleared
    UNION ALL
    SELECT object_key, NULL FROM object_deletions
"""
