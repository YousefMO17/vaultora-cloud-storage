"""Whose files are these? A label, not a login."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Request
from psycopg.rows import class_row

from .database import Database
from .errors import UnknownOwner

DEFAULT_OWNER = "local"


@dataclass(frozen=True)
class Owner:
    id: UUID
    name: str


class OwnerStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list(self) -> list[Owner]:
        with self._database.transaction() as conn:
            cursor = conn.cursor(row_factory=class_row(Owner))
            return cursor.execute("SELECT id, name FROM owners ORDER BY created_at, id").fetchall()

    def get(self, name: str) -> Owner:
        with self._database.transaction() as conn:
            cursor = conn.cursor(row_factory=class_row(Owner))
            owner = cursor.execute(
                "SELECT id, name FROM owners WHERE name = %s", (name,)
            ).fetchone()
        if owner is None:
            raise UnknownOwner("This owner does not exist.")
        return owner


def current_owner(request: Request, vaultora_owner: Annotated[str, Cookie()] = "") -> Owner:
    """The owner named by the cookie. Anyone can write any name into it.

    This separates data. It does not protect it: that needs a sign-in.
    """
    return request.app.state.services.owners.get(vaultora_owner or DEFAULT_OWNER)


CurrentOwner = Annotated[Owner, Depends(current_owner)]
