"""The device's own folder: what is in it, and changing it without losing a user's work."""

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from .state import STATE_FOLDER, Synced

CHUNK_BYTES = 1024 * 1024
WINDOWS_DEVICES = {"con", "prn", "aux", "nul"} | {
    f"{n}{i}" for n in ("com", "lpt") for i in "123456789"
}


class Changed(Exception):
    """The user touched the file after the scan. The next round looks at it again."""


@dataclass(frozen=True)
class LocalFile:
    size: int
    mtime_ns: int
    sha256: str


@dataclass
class Local:
    """Paths are relative and use "/", on every system."""

    files: dict[str, LocalFile] = field(default_factory=dict)
    folders: set[str] = field(default_factory=set)
    busy: set[str] = field(default_factory=set)  # Being written or locked. Hands off.
    problems: dict[str, str] = field(default_factory=dict)


def name_problem(name: str) -> str | None:
    """Only names that work on every system travel. The rules of Windows are the strictest."""
    if not name or name != name.strip() or name.endswith(".") or len(name) > 255:
        return "the name is empty, too long, or starts or ends with a space or a dot"
    if any(char in '<>:"/\\|?*' or ord(char) < 32 or ord(char) == 127 for char in name):
        return "the name has a character that some systems do not allow"
    if name.split(".")[0].lower() in WINDOWS_DEVICES or name.lower() == STATE_FOLDER:
        return "the name is reserved"
    return None


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def scan(root: Path, known: dict[str, Synced]) -> Local:
    """Read the whole tree. Contents are read only when size or time differ from `known`."""
    found = Local()
    waiting = [""]
    while waiting:
        folder = waiting.pop()
        # An error here ends the round. Guessing would report everything below as deleted.
        with os.scandir(root / folder) as entries:
            for entry in entries:
                path = f"{folder}/{entry.name}" if folder else entry.name
                if path.lower() == STATE_FOLDER:
                    continue
                if entry.is_symlink() or entry.is_junction():
                    found.problems[path] = "links are not followed"
                elif problem := name_problem(entry.name):
                    found.problems[path] = problem
                elif entry.is_dir():
                    found.folders.add(path)
                    waiting.append(path)
                else:
                    _look_at(root / path, path, known.get(path), found)
    return found


def _look_at(file: Path, path: str, known: Synced | None, found: Local) -> None:
    try:
        before = file.stat()
        if known and (known.size, known.mtime_ns) == (before.st_size, before.st_mtime_ns):
            digest = known.sha256
        else:
            digest = hash_file(file)
            after = file.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise Changed
    except (OSError, Changed):
        found.busy.add(path)
        return
    found.files[path] = LocalFile(before.st_size, before.st_mtime_ns, digest)


def expect(file: Path, seen: LocalFile | None) -> None:
    """Directly before replacing or removing a file: is it still what the scan saw?"""
    try:
        now = file.stat()
    except FileNotFoundError:
        now = None
    if (now is None) != (seen is None) or (
        now and seen and (now.st_size, now.st_mtime_ns) != (seen.size, seen.mtime_ns)
    ):
        raise Changed(f"{file.name} has just changed.")


def move(root: Path, old: str, new: str) -> None:
    """Rename without ever replacing. A change of case only is the same file."""
    source, target = root / old, root / new
    if target.exists() and not target.samefile(source):
        raise Changed(f"{new} has just appeared.")
    source.rename(target)
