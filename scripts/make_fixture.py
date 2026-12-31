"""Write practice files whose every byte is known.

notes.txt  exactly 13 UTF-8 bytes, no trailing newline.
big.bin    33 MiB: part 1 is all "A", part 2 all "B", and so on. In 8 MiB parts
           that is four full parts and a last part of 1 MiB. Change the number
           of parts with --parts, for example --parts 64 for a longer upload.
"""

import argparse
import hashlib
import sys
from pathlib import Path

CONTENT = b"Hello Youssef"
MIB = 1024 * 1024


def big_parts(count: int):
    for number in range(count):
        size = 8 * MIB if number < count - 1 else MIB
        yield bytes([ord("A") + number % 26]) * size


def write(root: Path, name: str, chunks) -> None:
    target = root / "fixtures" / name
    target.parent.mkdir(exist_ok=True)
    digest = hashlib.sha256()
    with target.open("wb") as file:
        for chunk in chunks:
            digest.update(chunk)
            file.write(chunk)
    print(f"path:   {target.relative_to(root).as_posix()}")
    print(f"bytes:  {target.stat().st_size}")
    print(f"sha256: {digest.hexdigest()}")


def main(root: Path, parts: int = 5) -> int:
    write(root, "notes.txt", [CONTENT])
    write(root, "big.bin", big_parts(parts))
    return 0


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--parts", type=int, choices=range(2, 256), metavar="2-255", default=5)
    sys.exit(main(Path(__file__).resolve().parent.parent, options.parse_args().parts))
