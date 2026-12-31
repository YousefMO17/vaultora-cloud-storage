"""Read a long list page by page, without losing or repeating a row."""

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass

from .errors import InvalidCursor

LARGEST_PAGE = 200


@dataclass(frozen=True)
class Page[Item]:
    items: list[Item]
    next_cursor: str | None


def encode_cursor(position: list[str]) -> str:
    """Pack the position of the last row. Clients pass it back and never read it."""
    return base64.urlsafe_b64encode(json.dumps(position).encode()).decode().rstrip("=")


def decode_cursor(cursor: str, length: int) -> list[str]:
    """Clients can send anything, so check that it is a list of `length` plain texts."""
    try:
        position = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if not isinstance(position, list) or len(position) != length:
            raise ValueError("unexpected shape")
        for value in position:
            # PostgreSQL text holds neither a zero byte nor half of a character pair.
            if not isinstance(value, str) or b"\0" in value.encode():
                raise ValueError("unexpected value")
    except ValueError as exc:
        raise InvalidCursor("This cursor is not valid. Start from the first page.") from exc
    return position


def make_page[Item](
    rows: list[Item], limit: int, position: Callable[[Item], list[str]]
) -> Page[Item]:
    """`rows` holds one row more than the page when another page exists."""
    if len(rows) <= limit:
        return Page(rows, None)
    return Page(rows[:limit], encode_cursor(position(rows[limit - 1])))
