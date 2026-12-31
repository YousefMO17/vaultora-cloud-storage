"""Two simulated devices for the tests, and a network that can fail on command."""

from contextlib import contextmanager
from pathlib import Path

from device.api import Api, Offline
from device.engine import Device
from device.state import State


class Computer:
    """One device with its folder. Closing and opening it is a restart of the program."""

    def __init__(self, root: Path, url: str, owner: str = "local") -> None:
        self.root = root
        self.api = Api(url, owner, name=root.name, timeout=10)
        self.said: list[str] = []
        self.open()

    def open(self) -> None:
        self.state = State(self.root)
        self.device = Device(self.root, self.api, self.state, self.said.append)

    def restart(self) -> None:
        self.state.close()
        self.open()

    def sync(self) -> int:
        return self.device.sync()

    def write(self, path: str, content: bytes | str) -> None:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content.encode() if isinstance(content, str) else content)

    def tree(self) -> dict[str, bytes | None]:
        """Everything a user would see. A folder has no content."""
        found = {}
        for item in self.root.rglob("*"):
            path = item.relative_to(self.root).as_posix()
            if not path.startswith(".vaultora"):
                found[path] = None if item.is_dir() else item.read_bytes()
        return found

    @contextmanager
    def loses(self, method: str, *, after: bool, times: int = 1):
        """The network breaks at one call: before it arrives, or after it was done."""
        real, left = getattr(self.api, method), [times]

        def broken(*args, **kwargs):
            if not left[0]:
                return real(*args, **kwargs)
            left[0] -= 1
            if after:
                real(*args, **kwargs)
            raise Offline("The test has cut the line.")

        setattr(self.api, method, broken)
        try:
            yield
        finally:
            delattr(self.api, method)


def settle(*computers: Computer) -> None:
    """Sync in turns until nobody has anything left to do."""
    for _ in range(10):
        if not sum([computer.sync() for computer in computers]):
            return
    raise AssertionError([computer.said[-5:] for computer in computers])
