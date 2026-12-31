"""Run a simulated device.

python -m device sync    FOLDER [--watch SECONDS] [--server URL] [--owner NAME]
python -m device status  FOLDER
python -m device compare FOLDER FOLDER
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
    port = "8085"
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


def sync(folder: Path, state: State, options) -> int:
    server = remembered(state, "server", options.server, default_server())
    owner = remembered(state, "owner", options.owner, "local")
    device = Device(folder, Api(server, owner), state, say=print)
    failures = 0
    while True:
        try:
            changes = device.sync()
            if failures:
                print("online     the server answers again")
            failures = 0
            if changes or not options.watch:
                print(f"in sync    {changes} change(s)")
                for path, problem in device.problems.items():
                    print(f"skipped    {path}: {problem}")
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


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m device",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", choices=["sync", "status", "compare"])
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--watch", type=float, metavar="SECONDS")
    parser.add_argument("--server")
    parser.add_argument("--owner")
    options = parser.parse_args()
    # A file may have a name that this terminal cannot show. That must not stop a sync.
    sys.stdout.reconfigure(errors="backslashreplace", line_buffering=True)

    if len(options.folders) != (2 if options.command == "compare" else 1):
        parser.error("compare needs two folders, the other commands need one")
    if options.command == "compare":
        found = differences(*options.folders)
        print("\n".join(found) or "Identical: same folders, same files, same bytes.")
        return 1 if found else 0

    folder = options.folders[0]
    if options.command == "status" and not folder.is_dir():
        parser.error(f"{folder} does not exist")
    try:
        state = State(folder)
    except InUse as exc:
        print(exc)
        return 3
    try:
        return status(state) if options.command == "status" else sync(folder, state, options)
    except Refused as exc:
        print(f"refused    {exc}")
        return 1
    except KeyboardInterrupt:
        print("stopped    Nothing is lost.")
        return 0
    finally:
        state.close()


if __name__ == "__main__":
    sys.exit(main())
