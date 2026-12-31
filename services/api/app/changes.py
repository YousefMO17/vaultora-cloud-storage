"""The change feed: what a client has not seen yet, each item once, in its state of now."""

from dataclasses import dataclass
from uuid import UUID

from psycopg.rows import class_row

from .database import Database
from .errors import CursorExpired, InvalidCursor
from .folders import Folder
from .metadata import COLUMNS, CURRENT, FileRecord, files_cursor
from .paging import decode_cursor, encode_cursor


@dataclass(frozen=True)
class Change:
    """Both None means: the item is gone."""

    kind: str
    id: UUID
    file: FileRecord | None = None
    folder: Folder | None = None


@dataclass(frozen=True)
class Changes:
    items: list[Change]
    cursor: str
    more: bool


class ChangeStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def since(self, owner_id: UUID, cursor: str | None, limit: int) -> Changes:
        """Without a cursor: everything there is, which is how a new client starts.

        "now" gives only a cursor, for a client that keeps no copy and just wants to notice.
        """
        with self._database.transaction() as conn:
            epoch, head = conn.execute(
                "SELECT epoch, seq FROM change_heads WHERE owner_id = %s", (owner_id,)
            ).fetchone()
            seen = _position(cursor, epoch, head)
            rows = conn.execute(
                """
                SELECT seq, kind, item_id FROM changes
                WHERE owner_id = %s AND seq > %s ORDER BY seq LIMIT %s
                """,
                (owner_id, seen, limit + 1),
            ).fetchall()
            page = rows[:limit]
            ids = [item_id for _, _, item_id in page]
            # An item may change again between these statements. Then this answer already
            # shows the new state, and a later page repeats it. Repeating does no harm.
            files = files_cursor(conn).execute(
                f"SELECT {COLUMNS} FROM {CURRENT} "  # noqa: S608
                "WHERE f.id = ANY(%s) AND f.deleted_at IS NULL",
                (ids,),
            )
            files = {file.id: file for file in files}
            folders = conn.cursor(row_factory=class_row(Folder)).execute(
                """
                SELECT id, owner_id, parent_id, name, created_at FROM folders WHERE id = ANY(%s)
                """,
                (ids,),
            )
            folders = {folder.id: folder for folder in folders}
        items = [Change(kind, id_, files.get(id_), folders.get(id_)) for _, kind, id_ in page]
        last = page[-1][0] if page else seen
        return Changes(items, encode_cursor([str(epoch), str(last)]), len(rows) > limit)


def _position(cursor: str | None, epoch: UUID, head: int) -> int:
    if cursor is None:
        return 0
    if cursor == "now":
        return head
    known, text = decode_cursor(cursor, 2)
    if not (text.isascii() and text.isdigit() and len(text) < 19):
        raise InvalidCursor("This cursor is not valid. Start without one.")
    # Another epoch: a backup was restored. Beyond the head: somebody put an older copy of
    # the database in place. Both times these numbers mean something else now.
    if known != str(epoch) or int(text) > head:
        raise CursorExpired("The history of changes has started again. Read it without a cursor.")
    return int(text)
