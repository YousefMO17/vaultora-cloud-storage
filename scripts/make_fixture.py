"""Write fixtures/notes.txt: exactly 13 UTF-8 bytes, no trailing newline."""

import hashlib
import sys
from pathlib import Path

CONTENT = b"Hello Youssef"


def main(root: Path) -> int:
    target = root / "fixtures" / "notes.txt"
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(CONTENT)
    print(f"path:   {target.relative_to(root).as_posix()}")
    print(f"bytes:  {len(CONTENT)}")
    print(f"sha256: {hashlib.sha256(CONTENT).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent.parent))
