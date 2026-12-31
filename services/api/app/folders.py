"""The folders table: a tree in which every folder knows its parent."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import class_row

from .database import Database
from .errors import FolderLoop, FolderNotEmpty, FolderNotFound, InvalidName, NameTaken
from .paging import Page, decode_cursor, make_page

log = logging.getLogger("vaultora")


@dataclass(frozen=True)
class Folder:
    id: UUID
    owner_id: UUID
    parent_id: UUID | None
    name: str
    created_at: datetime


def check_name(raw: str) -> str:
    """The rules for a name the user types. Nothing is removed silently."""
    name = raw.strip()
    if not name or name in {".", ".."}:
        raise InvalidName("Enter a name.")
    if len(name) > 255:
        raise InvalidName("The name is longer than 255 characters.")
    if any(char in "/\\" or ord(char) < 32 or ord(char) == 127 for char in name):
        raise InvalidName("The name contains a slash or a control character.")
    return name


def lock_tree(conn: psycopg.Connection, owner_id: UUID) -> None:
    """Let one change of an owner's files and folders happen at a time, until the commit.

    Everything that changes a file or a folder calls this FIRST. It keeps the tree free of
    loops. It also keeps two writers from waiting for each other's rows forever, because
    the triggers of the change feed end every change on one shared row per owner.
    """
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(owner_id),))


@contextmanager
def explained() -> Iterator[None]:
    """Turn the database's refusals into answers a user can act on."""
    try:
        yield
    except psycopg.errors.UniqueViolation as exc:
        raise NameTaken("A folder with this name already exists here.") from exc
    except psycopg.errors.ForeignKeyViolation as exc:
        raise FolderNotFound("No folder has this id.") from exc


class FolderStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def create(self, owner_id: UUID, parent_id: UUID | None, raw_name: str) -> Folder:
        name = check_name(raw_name)
        with explained(), self._database.transaction() as conn:
            lock_tree(conn, owner_id)
            folder = (
                conn.cursor(row_factory=class_row(Folder))
                .execute(
                    """
                    INSERT INTO folders (id, owner_id, parent_id, name) VALUES (%s, %s, %s, %s)
                    RETURNING id, owner_id, parent_id, name, created_at
                    """,
                    (uuid4(), owner_id, parent_id, name),
                )
                .fetchone()
            )
        log.info("folder_created", extra={"folder_id": str(folder.id)})
        return folder

    def path(self, owner_id: UUID, folder_id: UUID) -> list[Folder]:
        """The folder and everything above it, from the top down."""
        with self._database.transaction() as conn:
            return path_of(conn, owner_id, folder_id)

    def list(
        self, owner_id: UUID, parent_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[Folder]:
        """Folders in name order. Names are unique here, so a name is a position."""
        after = decode_cursor(cursor, 1)[0] if cursor else ""
        with self._database.transaction() as conn:
            if parent_id is not None:
                path_of(conn, owner_id, parent_id)
            rows = (
                conn.cursor(row_factory=class_row(Folder))
                .execute(
                    listing(parent_id),
                    {"owner": owner_id, "value": parent_id, "after": after, "limit": limit + 1},
                )
                .fetchall()
            )
        return make_page(rows, limit, lambda folder: [folder.name])

    def change(self, owner_id: UUID, folder_id: UUID, changes: dict) -> Folder:
        """Rename, move, or both. `changes` holds only what the client sent."""
        with explained(), self._database.transaction() as conn:
            # Without the lock, "A into B" and "B into A" could both pass the check.
            lock_tree(conn, owner_id)
            current = path_of(conn, owner_id, folder_id)[-1]
            name = check_name(changes["name"]) if "name" in changes else current.name
            parent_id = changes.get("parent_id", current.parent_id)
            if parent_id is not None:
                above = path_of(conn, owner_id, parent_id)
                if folder_id in {folder.id for folder in above}:
                    raise FolderLoop("A folder cannot move into itself or below itself.")
            changed = (
                conn.cursor(row_factory=class_row(Folder))
                .execute(
                    """
                    UPDATE folders SET name = %s, parent_id = %s WHERE id = %s AND owner_id = %s
                    RETURNING id, owner_id, parent_id, name, created_at
                    """,
                    (name, parent_id, folder_id, owner_id),
                )
                .fetchone()
            )
        log.info("folder_changed", extra={"folder_id": str(folder_id)})
        return changed

    def delete(self, owner_id: UUID, folder_id: UUID) -> None:
        """Delete an empty folder. The foreign keys decide what empty means."""
        try:
            with self._database.transaction() as conn:
                lock_tree(conn, owner_id)
                deleted = conn.execute(
                    "DELETE FROM folders WHERE id = %s AND owner_id = %s", (folder_id, owner_id)
                ).rowcount
        except psycopg.errors.ForeignKeyViolation as exc:
            raise FolderNotEmpty("The folder is not empty.") from exc
        if not deleted:
            raise FolderNotFound("No folder has this id.")
        log.info("folder_deleted", extra={"folder_id": str(folder_id)})


def listing(parent_id: UUID | None) -> str:
    """The query behind one page of folders. Why it sorts by parent_id: see metadata.listing."""
    return f"""
        SELECT id, owner_id, parent_id, name, created_at
        FROM folders
        WHERE owner_id = %(owner)s AND {equals("parent_id", parent_id)} AND name > %(after)s
        ORDER BY parent_id, name
        LIMIT %(limit)s
        """  # noqa: S608


def equals(column: str, value: UUID | None) -> str:
    """NULL is never equal to anything in SQL, so the top level needs its own words.

    `IS NOT DISTINCT FROM` would cover both cases, but it cannot use an index.
    """
    return f"{column} IS NULL" if value is None else f"{column} = %(value)s"


def path_of(conn: psycopg.Connection, owner_id: UUID, folder_id: UUID) -> list[Folder]:
    folders = (
        conn.cursor(row_factory=class_row(Folder))
        .execute(
            """
            WITH RECURSIVE above AS (
                SELECT f.*, 0 AS distance FROM folders f WHERE id = %s AND owner_id = %s
                UNION ALL
                SELECT p.*, above.distance + 1 FROM folders p JOIN above ON p.id = above.parent_id
            )
            SELECT id, owner_id, parent_id, name, created_at FROM above ORDER BY distance DESC
            """,
            (folder_id, owner_id),
        )
        .fetchall()
    )
    if not folders:
        raise FolderNotFound("No folder has this id.")
    return folders
