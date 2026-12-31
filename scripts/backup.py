"""Save the whole vault outside of it, and prove that the copy can be used.

    python scripts/backup.py save    FOLDER
    python scripts/backup.py drill   FOLDER
    python scripts/backup.py restore FOLDER --project NAME --port PORT

"drill" restores into a disposable project, compares every byte and removes it again.
"restore" does the same and leaves the new project running. Neither touches this lab.
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# An old backup holds versions that retention would remove at once. A copy that was made to
# look into the past keeps everything for ten years.
KEEP_ALL = {"VERSION_KEEP_SECONDS": "315360000", "TRASH_KEEP_SECONDS": "315360000"}
DUMP, OBJECTS, NOTE = "database.dump", "objects.tar", "backup.json"


def compose(*args: str, project: str = "", port: int | None = None, check: bool = True, **streams):
    """Run Docker Compose here, or for another project that has its own volumes and port."""
    command = ["docker", "compose"] + (["--project-name", project] if project else [])
    env = os.environ | ({} if port is None else KEEP_ALL | {"VAULTORA_PORT": str(port)})
    return subprocess.run([*command, *args], cwd=ROOT, env=env, check=check, **streams)  # noqa: S603


def save(folder: Path) -> None:
    folder.mkdir(parents=True)  # An existing folder may hold an older backup: refuse it.
    # Rows first, bytes second. An object is never overwritten, so everything the dump
    # names is still in the store afterwards, as long as nothing deletes objects meanwhile.
    # Only the worker does that. The API keeps working during the backup.
    compose("stop", "worker")
    try:
        with (folder / DUMP).open("xb") as target:
            compose(
                "exec", "-T", "db",
                "pg_dump", "--username", "vaultora_admin", "--format", "custom", "vaultora",
                stdout=target,
            )  # fmt: skip
        with (folder / OBJECTS).open("xb") as target:
            compose("exec", "-T", "api", "python", "-m", "app.transfer", "export", stdout=target)
    finally:
        compose("start", "worker")
    # Written last. A folder without this file is an interrupted backup.
    note = {
        "saved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "bytes": {name: (folder / name).stat().st_size for name in (DUMP, OBJECTS)},
    }
    (folder / NOTE).write_text(json.dumps(note, indent=2) + "\n", encoding="utf-8")
    print(f"Saved to {folder}: {note['bytes']}")


def restore(folder: Path, project: str, port: int) -> int:
    """Fill a NEW project from a backup, then compare every row with its bytes."""
    if not (folder / NOTE).exists():
        raise SystemExit(f"{folder} holds no complete backup.")
    if has_volumes(project):
        raise SystemExit(f"The project {project} already has data. Choose a new name.")

    def run(*args: str, **options):
        return compose(*args, project=project, port=port, **options)

    run("up", "--detach", "--wait", "db", "objects")
    with (folder / DUMP).open("rb") as source:
        run(
            "exec", "-T", "db",
            "pg_restore", "--username", "vaultora_admin", "--dbname", "vaultora",
            "--exit-on-error", "--single-transaction",
            stdin=source,
        )  # fmt: skip
    with (folder / OBJECTS).open("rb") as source:
        # "run" starts the migrations first. A backup of an older release is upgraded here.
        run("run", "--rm", "-T", "api", "python", "-m", "app.transfer", "import", stdin=source)
    run("up", "--detach", "--wait")
    return run(
        "exec", "-T", "worker", "python", "-m", "app.check", "--read", check=False
    ).returncode


def has_volumes(project: str) -> bool:
    label = f"label=com.docker.compose.project={project}"
    command = ["docker", "volume", "ls", "--quiet", "--filter", label]
    return bool(subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip())  # noqa: S603


def drill(folder: Path) -> int:
    """A backup that was never restored is a hope. This turns it into a fact."""
    project = f"vaultora-drill-{secrets.token_hex(4)}"
    started = datetime.now(UTC)
    try:
        result = restore(folder, project, port=0)  # Port 0 means: any free port.
    finally:
        # The random name above belongs to this run alone, and so do these volumes.
        compose("down", "--volumes", project=project)
    seconds = (datetime.now(UTC) - started).total_seconds()
    print(f"Drill {'passed' if result == 0 else 'FAILED'} after {seconds:.0f} seconds.")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=["save", "drill", "restore"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--port", type=int)
    options = parser.parse_args()
    folder = options.folder.resolve()
    if options.command == "save":
        save(folder)
        return 0
    if options.command == "drill":
        return drill(folder)
    if not options.project or not options.port:
        parser.error("restore needs --project and --port")
    return restore(folder, options.project, options.port)


if __name__ == "__main__":
    sys.exit(main())
