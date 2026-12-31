"""Create .env from .env.example with random local-only secrets.

An existing .env is never changed: its passwords match the existing volumes.
"""

import secrets
import sys
from pathlib import Path

PLACEHOLDER = "CHANGE_ME"


def render(example: str) -> str:
    lines = []
    for line in example.splitlines():
        if line.endswith(f"={PLACEHOLDER}"):
            line = line.removesuffix(PLACEHOLDER) + secrets.token_hex(16)
        lines.append(line)
    return "\n".join(lines) + "\n"


def main(root: Path) -> int:
    target = root / ".env"
    if target.exists():
        print(".env already exists: left unchanged.")
        return 0
    example = (root / ".env.example").read_text(encoding="utf-8")
    target.write_text(render(example), encoding="utf-8", newline="\n")
    print(".env created with random local secrets.")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent.parent))
