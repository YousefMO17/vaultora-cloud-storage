"""What the device remembers between two runs, in one SQLite file inside its folder."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

STATE_FOLDER = ".vaultora"

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (name TEXT PRIMARY KEY, value TEXT NOT NULL);
-- The vault as the server last described it.
CREATE TABLE IF NOT EXISTS remote (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, parent_id TEXT, name TEXT NOT NULL,
    version INTEGER, size INTEGER, sha256 TEXT
);
-- The last state in which this device and the server agreed about an item.
CREATE TABLE IF NOT EXISTS synced (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, path TEXT NOT NULL,
    version INTEGER, size INTEGER, sha256 TEXT, mtime_ns INTEGER
);
"""


class InUse(Exception):
    """Another process keeps this folder in sync already."""


@dataclass(frozen=True)
class Remote:
    id: str
    kind: str
    parent_id: str | None
    name: str
    version: int | None = None
    size: int | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class Synced:
    """mtime_ns saves reading the file: same path, size and time means same content."""

    id: str
    kind: str
    path: str
    version: int | None = None
    size: int | None = None
    sha256: str | None = None
    mtime_ns: int | None = None


@dataclass(frozen=True)
class Pending:
    """An upload that was sent and whose answer has not arrived."""

    path: str
    sha256: str
    operation_id: str | None = None
    upload_id: str | None = None  # Instead of the operation id, for a large file.


class State:
    def __init__(self, root: Path) -> None:
        folder = root / STATE_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(folder / "state.db", timeout=0, autocommit=True)
        try:
            # Keeps the file locked until close. Two processes would undo each other's work.
            self._db.execute("PRAGMA locking_mode = EXCLUSIVE")
            self._db.execute("BEGIN EXCLUSIVE")
            self._db.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            self._db.close()
            raise InUse(f"Another process is syncing {root}.") from exc
        self._db.executescript(SCHEMA)
        self._load()

    def _load(self) -> None:
        """Keep the agreements in memory as well. Every round asks about every file."""
        self._synced = {row[0]: Synced(*row) for row in self._db.execute("SELECT * FROM synced")}
        self._at = {item.path: item for item in self._synced.values()}

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def together(self) -> Iterator[None]:
        """All of it or nothing, also when the computer loses power."""
        self._db.execute("BEGIN")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            self._load()
            raise
        self._db.execute("COMMIT")

    def note(self, name: str) -> str | None:
        row = self._db.execute("SELECT value FROM notes WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None

    def set_note(self, name: str, value: str | None) -> None:
        if value is None:
            self._db.execute("DELETE FROM notes WHERE name = ?", (name,))
        else:
            self._db.execute("INSERT OR REPLACE INTO notes VALUES (?, ?)", (name, value))

    @property
    def pending(self) -> Pending | None:
        text = self.note("pending")
        return Pending(**json.loads(text)) if text else None

    @pending.setter
    def pending(self, value: Pending | None) -> None:
        self.set_note("pending", json.dumps(vars(value)) if value else None)

    # The server's side

    def remote(self) -> list[Remote]:
        return [Remote(*row) for row in self._db.execute("SELECT * FROM remote")]

    def save_remote(self, item: Remote) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO remote VALUES (?, ?, ?, ?, ?, ?, ?)", tuple(vars(item).values())
        )

    def drop_remote(self, item_id: str) -> None:
        self._db.execute("DELETE FROM remote WHERE id = ?", (item_id,))

    # What both sides agreed on

    def synced(self, kind: str) -> dict[str, Synced]:
        return {id_: item for id_, item in self._synced.items() if item.kind == kind}

    def synced_as(self, item_id: str) -> Synced | None:
        return self._synced.get(item_id)

    def synced_at(self, path: str) -> Synced | None:
        return self._at.get(path)

    def save_synced(self, item: Synced) -> None:
        before = self._at.get(item.path)
        if before and before.id != item.id:
            self.drop_synced(before.id)  # One path holds one item. An older claim is over.
        self._db.execute(
            "INSERT OR REPLACE INTO synced VALUES (?, ?, ?, ?, ?, ?, ?)", tuple(vars(item).values())
        )
        if old := self._synced.get(item.id):
            del self._at[old.path]
        self._synced[item.id] = self._at[item.path] = item

    def drop_synced(self, item_id: str) -> None:
        item = self._synced.pop(item_id, None)
        if item:
            del self._at[item.path]
            self._db.execute("DELETE FROM synced WHERE id = ?", (item_id,))

    def start_over(self) -> None:
        """Forget every agreement. The files on the disk stay and are compared again."""
        with self.together():
            self._db.execute("DELETE FROM remote")
            self._db.execute("DELETE FROM synced")
            self.set_note("cursor", None)
        self._load()
