"""One round of sync: ask, look, bring the disk up to date, then send what is new here.

Three descriptions of the same files meet here:

    remote   what the server has       (from the change feed)
    local    what the disk has         (from a scan)
    synced   what both had last time   (from state.db)

Local and remote alone cannot tell "new there" from "deleted here". With the third one,
whoever differs from it is the side that changed. If both did, this device sends its work with
the version it was made from, and the server keeps both results as two files. Every step writes
down its result at once, so a round may stop anywhere and the next one continues.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from .api import Api, Refused
from .disk import Changed, Local, LocalFile, expect, hash_file, move, name_problem, scan
from .state import STATE_FOLDER, Pending, Remote, State, Synced

MOST_ROUNDS = 20


@dataclass(frozen=True)
class Placed:
    """A remote item together with the path it has on this device."""

    item: Remote
    path: str


def place(items: list[Remote]) -> tuple[dict[str, Placed], dict[str, str]]:
    """Give every remote item a path. The second result: items this device cannot hold."""
    inside = defaultdict(list)
    for item in items:
        inside[item.parent_id].append(item)
    placed: dict[str, Placed] = {}
    waiting = [(None, "")]
    refused: dict[str, str] = {}
    while waiting:
        parent_id, folder = waiting.pop()
        names = set()
        # Folders first. The order must be the same every time, so that the same one wins.
        for item in sorted(inside[parent_id], key=lambda item: (item.kind == "file", item.id)):
            path = f"{folder}/{item.name}" if folder else item.name
            if problem := name_problem(item.name):
                refused[item.id] = f"{path}: {problem}"
            elif item.name.casefold() in names:
                refused[item.id] = f"{path}: another item has this name, except for its case"
            else:
                names.add(item.name.casefold())
                placed[item.id] = Placed(item, path)
                if item.kind == "folder":
                    waiting.append((item.id, path))
    for item in items:
        # Below a refused folder, or its folder arrives with a later page.
        if item.id not in placed:
            refused.setdefault(item.id, f"{item.name}: its folder is not on this device")
    return placed, refused


class Device:
    def __init__(self, root: Path, api: Api, state: State, say: Callable[[str], None]) -> None:
        self._root = root
        self._api = api
        self._state = state
        self._say = say
        self._changes = 0
        self.problems: dict[str, str] = {}

    def sync(self) -> int:
        """Rounds until one finds nothing to do. Returns how many things have changed."""
        total = 0
        for _ in range(MOST_ROUNDS):
            self._changes = 0
            self._round()
            total += self._changes
            if not self._changes:
                break
        return total

    def _round(self) -> None:
        self.problems = {}
        self._settle()
        self._pull()
        placed, refused = place(self._state.remote())
        known = {item.path: item for item in self._state.synced("file").values()}
        local = scan(self._root, known)
        self.problems |= local.problems | refused
        self._down(placed, refused, local)
        self._up(placed, local)

    # Talking about what happened

    def _did(self, what: str, path: str) -> None:
        self._changes += 1
        self._say(f"{what:<10} {path}")

    def _report(self, what: str, path: str, record: dict) -> None:
        if record["conflict_of"]:
            # The bytes are safe, but under another name. The next round follows that name here
            # as well, and then this path is free for the version of the other device.
            self._did("conflict", f"{path}: yours is kept as {record['original_name']}")
        else:
            self._did(what, f"{path} (version {record['version']})")

    def _try(self, path: str, step: Callable, *args) -> None:
        """One file that cannot be handled must not stop the others. Being offline does."""
        try:
            step(*args)
        except (Refused, Changed, OSError) as exc:
            self.problems[path] = str(exc)

    # Asking the server

    def _settle(self) -> None:
        """An upload was sent and no answer came. Ask before doing anything else.

        Otherwise the change feed shows a version that this device does not recognise as its
        own, and it looks as if somebody else had changed the file.
        """
        pending = self._state.pending
        if pending is None:
            return
        try:
            if pending.upload_id is None:
                record = self._api.result_of(pending.operation_id)
            elif self._api.get_upload(pending.upload_id)["status"] == "completed":
                record = self._api.complete(pending.upload_id)
            else:
                return  # Some parts are missing. _send_large continues with them.
        except Refused:
            return  # Not done. The same id is used again if the file is still the same.
        self._agree(record, pending.path, None)
        self._report("confirmed", pending.path, record)

    def _pull(self) -> None:
        """Read the change feed to its end. Items and cursor are saved in one transaction."""
        cursor = self._state.note("cursor")
        while True:
            try:
                page = self._api.changes(cursor)
            except Refused as no:
                if no.code != "cursor_expired":
                    raise
                self._did("start over", "the server was restored from a backup")
                self._state.start_over()
                cursor = None
                continue
            with self._state.together():
                for change in page["items"]:
                    self._note_change(change)
                self._state.set_note("cursor", page["cursor"])
            cursor = page["cursor"]
            if not page["more"]:
                return

    def _note_change(self, change: dict) -> None:
        if folder := change["folder"]:
            item = Remote(folder["id"], "folder", folder["parent_id"], folder["name"])
        elif file := change["file"]:
            item = Remote(
                file["id"], "file", file["folder_id"], file["original_name"],
                file["version"], file["size_bytes"], file["sha256"],
            )  # fmt: skip
        else:
            self._state.drop_remote(change["id"])
            return
        self._state.save_remote(item)

    # From the server to the disk

    def _down(self, placed: dict[str, Placed], refused: dict[str, str], local: Local) -> None:
        left = self._folders_down(placed, refused, local)
        files = {id_: here for id_, here in placed.items() if here.item.kind == "file"}
        for synced in self._state.synced("file").values():
            if (
                synced.id not in files
                and synced.id not in refused
                and synced.path not in local.busy
            ):
                self._try(synced.path, self._remove, synced, local)
        self._move_all(files, local)
        for here in files.values():
            self._try(here.path, self._update, here, local)

        used = {here.path for here in placed.values()}
        for path in sorted(left, key=len, reverse=True):
            if path in local.folders and path not in used:
                try:
                    (self._root / path).rmdir()
                    local.folders.discard(path)
                except OSError:
                    pass  # Not empty: the user has put something new into it.

    def _folders_down(self, placed, refused, local: Local) -> set[str]:
        """Create folders, parents first. Returns the paths that may be empty afterwards."""
        left = set()
        synced = self._state.synced("folder")
        for id_, here in placed.items():
            if here.item.kind != "folder" or (id_ in synced and synced[id_].path == here.path):
                continue
            self._try(here.path, self._make_folder, here, local)
            if id_ in synced:
                left.add(synced[id_].path)
        for id_, old in synced.items():
            if id_ not in placed and id_ not in refused:
                left.add(old.path)
                self._state.drop_synced(id_)
        return left

    def _make_folder(self, here: Placed, local: Local) -> None:
        if here.path not in local.folders:
            (self._root / here.path).mkdir(parents=True, exist_ok=True)
            local.folders.add(here.path)
            self._did("folder", here.path)
        self._state.save_synced(Synced(here.item.id, "folder", here.path))

    def _remove(self, synced: Synced, local: Local) -> None:
        """Deleted on the server. A copy with unsent work stays and is sent as a new file."""
        found = local.files.get(synced.path)
        if found and found.sha256 == synced.sha256:
            expect(self._root / synced.path, found)
            (self._root / synced.path).unlink()
            del local.files[synced.path]
            self._did("removed", synced.path)
        self._state.drop_synced(synced.id)

    def _move_all(self, files: dict[str, Placed], local: Local) -> None:
        """Follow renames and moves. A place is free only after its old owner has left."""
        waiting = {
            synced.id: synced
            for synced in self._state.synced("file").values()
            if synced.id in files
            and synced.path != files[synced.id].path
            and not {synced.path, files[synced.id].path} & local.busy
        }
        while waiting:
            taken = {synced.path: synced.id for synced in self._state.synced("file").values()}
            free = [id_ for id_ in waiting if files[id_].path not in taken]
            for id_ in free:
                synced = waiting.pop(id_)
                self._try(synced.path, self._move, synced, files[id_].path, local)
            if not free:
                # A circle, for example two files that swapped names: one steps aside.
                circle = [id_ for id_ in waiting if taken[files[id_].path] in waiting]
                if not circle:
                    return  # Somebody busy is in the way. The next round tries again.
                synced = waiting.pop(circle[0])
                aside = f"{synced.path}.{uuid4().hex[:8]}"
                self._try(synced.path, self._move, synced, aside, local)
                moved = self._state.synced_as(synced.id)
                if moved.path == aside:
                    waiting[synced.id] = moved

    def _move(self, synced: Synced, target: str, local: Local) -> None:
        here, there = local.files.get(synced.path), local.files.get(target)
        if here and there is None:
            expect(self._root / synced.path, here)
            move(self._root, synced.path, target)
            local.files[target] = local.files.pop(synced.path)
            self._did("moved", f"{synced.path} -> {target}")
        else:
            if here and here.sha256 == synced.sha256:
                expect(self._root / synced.path, here)
                (self._root / synced.path).unlink()
                del local.files[synced.path]
            if there and there.sha256 != synced.sha256:
                # The user has a file of their own at the new place. It was not made from this
                # one, so it must not replace it. _up sends it as new, and both are kept.
                self._state.drop_synced(synced.id)
                return
        self._state.save_synced(replace(synced, path=target))

    def _update(self, here: Placed, local: Local) -> None:
        """Bring the content of one file up to date, unless the user has changed it here."""
        item, path = here.item, here.path
        synced, owner = self._state.synced_as(item.id), self._state.synced_at(path)
        if path in local.busy or (synced and synced.path != path) or (owner and owner != synced):
            return
        if synced and synced.version == item.version:
            return
        found = local.files.get(path)
        untouched = found is None or (synced and found.sha256 == synced.sha256)
        if untouched and (found is None or found.sha256 != item.sha256):
            self._download(item, path, found, local)
            return
        if found.sha256 == item.sha256:  # The same bytes are here already.
            self._state.save_synced(
                Synced(item.id, "file", path, item.version, item.size, item.sha256, None)
            )
        # Otherwise both sides have changed it. The agreement stays as old as it is, because it
        # says what our work was made from. _up sends it, and the server keeps both.

    def _download(self, item: Remote, path: str, found: LocalFile | None, local: Local) -> None:
        """Into a temporary file, check it, then replace in one step. Never half a file."""
        arriving = self._root / STATE_FOLDER / "arriving"
        if self._api.download(item.id, item.version, arriving) != item.sha256:
            raise Changed("The download was damaged on its way.")
        target = self._root / path
        expect(target, found)
        # The user may have removed the folder. A file that changed since then brings it back.
        target.parent.mkdir(parents=True, exist_ok=True)
        local.folders |= {parent.as_posix() for parent in Path(path).parents} - {"."}
        arriving.replace(target)
        now = target.stat()
        local.files[path] = LocalFile(now.st_size, now.st_mtime_ns, item.sha256)
        self._state.save_synced(
            Synced(item.id, "file", path, item.version, item.size, item.sha256, now.st_mtime_ns)
        )
        self._did("received", f"{path} (version {item.version})")

    # From the disk to the server

    def _up(self, placed: dict[str, Placed], local: Local) -> None:
        for path in sorted(local.folders):
            self._try(path, self._folder_id, path)

        files = {
            synced.path: synced
            for synced in self._state.synced("file").values()
            if synced.id in placed and placed[synced.id].path == synced.path
        }
        claimed = {synced.path for synced in self._state.synced("file").values()}
        fresh = {path for path in local.files if path not in claimed}
        for path, synced in files.items():
            if path in local.busy:
                continue
            found = local.files.get(path)
            if found is None:
                # A file that _down could not bring up to date waits for the next round.
                # Deleting a version that was never here would throw away unseen work.
                if placed[synced.id].item.version == synced.version:
                    self._try(path, self._gone, synced, fresh, local)
            elif found.sha256 != synced.sha256:
                self._try(path, self._send, path, found)
        for path in sorted(fresh):
            self._try(path, self._send, path, local.files[path])

        folders = self._state.synced("folder").values()
        for folder in sorted(folders, key=lambda folder: len(folder.path), reverse=True):
            if folder.path not in local.folders and folder.id in placed:
                self._try(folder.path, self._folder_gone, folder)

    def _folder_id(self, path: str) -> str | None:
        """The server's id of a folder on this disk. Creates it there if it is new."""
        if not path:
            return None
        known = self._state.synced_at(path)
        if known and known.kind == "folder":
            return known.id
        parent, _, name = path.rpartition("/")
        made = self._api.create_folder(name, self._folder_id(parent))
        self._state.save_synced(Synced(made["id"], "folder", path))
        self._did("sent", f"{path}/")
        return made["id"]

    def _gone(self, synced: Synced, fresh: set[str], local: Local) -> None:
        """Missing here. The same content under a new name means: renamed, not deleted."""
        name = synced.path.rpartition("/")[2]
        same = [path for path in fresh if local.files[path].sha256 == synced.sha256]
        same.sort(key=lambda path: (path.rpartition("/")[2] != name, path))
        try:
            if same and synced.size:
                folder, _, new_name = same[0].rpartition("/")
                self._api.place_file(synced.id, new_name, self._folder_id(folder))
                fresh.discard(same[0])
                found = local.files[same[0]]
                self._state.save_synced(
                    replace(synced, path=same[0], size=found.size, mtime_ns=found.mtime_ns)
                )
                self._did("renamed", f"{synced.path} -> {same[0]}")
                return
            self._api.delete_file(synced.id, synced.version)
            self._did("deleted", synced.path)
        except Refused as no:
            if no.code == "version_changed":
                self._changes += 1  # Edited a moment ago. The next round brings it back here.
                return
            if no.status != 404:
                raise
        self._state.drop_synced(synced.id)  # Also after a 404: somebody else was faster.

    def _folder_gone(self, folder: Synced) -> None:
        try:
            self._api.delete_folder(folder.id)
            self._did("deleted", f"{folder.path}/")
        except Refused as no:
            # Not empty: another device has put something into it. Forget our copy of it,
            # and the next round creates the folder here again.
            if no.code not in ("folder_not_found", "folder_not_empty"):
                raise
            self._changes += 1
        self._state.drop_synced(folder.id)

    def _send(self, path: str, found: LocalFile) -> None:
        folder, _, name = path.rpartition("/")
        folder_id = self._folder_id(folder)
        known = self._state.synced_at(path)
        base = f"{known.id}:{known.version}" if known else "new"
        waiting = self._state.pending
        if waiting and (waiting.path, waiting.sha256) != (path, found.sha256):
            if waiting.upload_id:
                self._drop_upload(waiting.upload_id)
            waiting = None
        if found.size > self._api.small_bytes:
            record = self._send_large(path, name, folder_id, found, base, waiting)
        else:
            data = (self._root / path).read_bytes()
            expect(self._root / path, found)
            operation_id = waiting.operation_id if waiting else str(uuid4())
            # Written down BEFORE sending. If no answer comes, this is all we know.
            self._state.pending = Pending(path, found.sha256, operation_id)
            record = self._api.upload(name, folder_id, data, operation_id, base)
        self._agree(record, path, found.mtime_ns)
        self._report("sent", path, record)

    def _send_large(self, path, name, folder_id, found, base, waiting: Pending | None) -> dict:
        upload = None
        if waiting:
            try:
                upload = self._api.get_upload(waiting.upload_id)
            except Refused:
                pass
        if upload is None or upload["status"] not in ("open", "completing"):
            upload = self._api.start_upload(name, folder_id, found.size, base)
            self._state.pending = Pending(path, found.sha256, upload_id=upload["id"])
        for number in self._api.send_parts(upload, self._root / path):
            self._say(f"{'part':<10} {path} {number}/{upload['part_count']}")
        # If the file changed meanwhile, the hash in the answer differs from the disk, and the
        # next round sends the file again.
        return self._api.complete(upload["id"])

    def _drop_upload(self, upload_id: str) -> None:
        try:
            self._api.cancel_upload(upload_id)
        except Refused:
            pass  # Finished or expired in the meantime.

    def _agree(self, record: dict, path: str, mtime_ns: int | None) -> None:
        with self._state.together():
            self._state.save_synced(
                Synced(
                    record["id"], "file", path, record["version"],
                    record["size_bytes"], record["sha256"], mtime_ns,
                )
            )  # fmt: skip
            self._state.pending = None


def differences(first: Path, second: Path) -> list[str]:
    """Compare two device folders byte by byte through their hashes. Empty means: converged."""
    trees = []
    for root in (first, second):
        found = scan(root, {})
        tree = {path: file.sha256 for path, file in found.files.items()}
        tree |= {f"{path}/": "" for path in found.folders}
        tree |= {path: hash_file(root / path) for path in found.busy}
        trees.append(tree)
    lines = []
    for path in sorted(trees[0].keys() | trees[1].keys()):
        if path not in trees[1]:
            lines.append(f"only in {first.name}: {path}")
        elif path not in trees[0]:
            lines.append(f"only in {second.name}: {path}")
        elif trees[0][path] != trees[1][path]:
            lines.append(f"different content: {path}")
    return lines
