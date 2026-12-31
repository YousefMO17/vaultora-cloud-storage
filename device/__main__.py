"""Run a simulated device.

python -m device sync      FOLDER [--watch SECONDS] [--server URL] [--owner NAME]
python -m device status    FOLDER
python -m device conflicts FOLDER
python -m device resolve   FOLDER --file PATH --keep original|other|both
python -m device compare   FOLDER FOLDER
"""

import argparse
import random
import sys
import time
from pathlib import Path

from .api import Api, Offline, Refused
from .engine import Device, differences
from .state import InUse, State

LONGEST_WAIT = 60


def default_server() -> str:
    """The port of the vault in the current folder."""
    port = "8086"
    if Path(".env").is_file():
        for line in Path(".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("VAULTORA_PORT="):
                port = line.partition("=")[2].strip()
    return f"http://127.0.0.1:{port}"


def remembered(state: State, name: str, wanted: str | None, default: str) -> str:
    """Set once, at the first sync. Another server would look like: everything was deleted."""
    known = state.note(name)
    if known and wanted and wanted != known:
        raise SystemExit(f"This folder belongs to {name} {known}. Use a new folder for {wanted}.")
    if not known:
        state.set_note(name, wanted or default)
    return state.note(name)


def connect(folder: Path, state: State, options) -> Api:
    server = remembered(state, "server", options.server, default_server())
    owner = remembered(state, "owner", options.owner, "local")
    return Api(server, owner, name=folder.resolve().name)


def sync(folder: Path, state: State, options) -> int:
    device = Device(folder, connect(folder, state, options), state, say=print)
    failures = 0
    while True:
        try:
            changes = device.sync()
            if changes or failures or not options.watch:
                print(f"in sync    {changes} change(s)")
                for path, problem in device.problems.items():
                    print(f"skipped    {path}: {problem}")
            failures = 0
            if not options.watch:
                return 1 if device.problems else 0
            time.sleep(options.watch)
        except Offline as exc:
            failures += 1
            print(f"offline    {exc} Nothing is lost.")
            if not options.watch:
                return 2
            # Wait longer after every failure, and never all devices at the same moment.
            time.sleep(min(LONGEST_WAIT, 2**failures) * random.uniform(0.5, 1))  # noqa: S311


def status(state: State) -> int:
    print(f"server     {state.note('server')} as {state.note('owner')}")
    print(f"files      {len(state.synced('file'))} agreed with the server")
    print(f"cursor     {state.note('cursor')}")
    print(f"pending    {state.pending or 'nothing'}")
    return 0


def conflicts(folder: Path, state: State, options) -> int:
    """What is waiting for a decision, with the paths on this device."""
    found = connect(folder, state, options).conflicts()
    for conflict in found:
        for half in ("original", "other"):
            here = state.synced_as(conflict[half]["id"])
            path = here.path if here else f"{conflict[half]['original_name']} (not here yet)"
            print(f"{half:<10} {path} (version {conflict[half]['version']})")
        base = conflict["base_version"]
        started = f"version {base}" if base else "nothing: both were new"
        print(f"           sent by {conflict['device'] or 'a web page'}, made from {started}\n")
    print(f"{len(found)} conflict(s)")
    return 0


def resolve(folder: Path, state: State, options) -> int:
    """Decide about the two versions that are in THIS folder, not about newer ones."""
    api = connect(folder, state, options)
    wanted = state.synced_at(options.file.as_posix())
    for conflict in api.conflicts():
        ids = conflict["original"]["id"], conflict["other"]["id"]
        original, other = (state.synced_as(id_) for id_ in ids)
        if wanted is None or original is None or other is None or wanted.id not in ids:
            continue
        api.resolve(
            conflict["id"],
            {
                "keep": options.keep,
                "original_version": original.version,
                "other_version": other.version,
            },
        )
        print(f"resolved   {original.path}: kept {options.keep}")
        return sync(folder, state, options)
    print(f"refused    {options.file} is not part of an open conflict here.")
    return 1


COMMANDS = {"sync": sync, "conflicts": conflicts, "resolve": resolve}


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m device",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", choices=[*COMMANDS, "status", "compare"])
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--watch", type=float, metavar="SECONDS")
    parser.add_argument("--server")
    parser.add_argument("--owner")
    parser.add_argument("--file", type=Path, help="either half of a conflict")
    parser.add_argument("--keep", choices=["original", "other", "both"])
    options = parser.parse_args()
    # A file may have a name that this terminal cannot show. That must not stop a sync.
    sys.stdout.reconfigure(errors="backslashreplace", line_buffering=True)

    if len(options.folders) != (2 if options.command == "compare" else 1):
        parser.error("compare needs two folders, the other commands need one")
    if options.command == "compare":
        found = differences(*options.folders)
        print("\n".join(found) or "Identical: same folders, same files, same bytes.")
        return 1 if found else 0

    if options.command == "resolve" and not (options.file and options.keep):
        parser.error("resolve needs --file and --keep")
    folder = options.folders[0]
    if options.command != "sync" and not folder.is_dir():
        parser.error(f"{folder} does not exist")
    try:
        state = State(folder)
    except InUse as exc:
        print(exc)
        return 3
    try:
        if options.command == "status":
            return status(state)
        return COMMANDS[options.command](folder, state, options)
    except Refused as exc:
        print(f"refused    {exc}")
        return 1
    except Offline as exc:
        print(f"offline    {exc} Nothing has changed.")
        return 2
    except KeyboardInterrupt:
        print("stopped    Nothing is lost.")
        return 0
    finally:
        state.close()


if __name__ == "__main__":
    sys.exit(main())
