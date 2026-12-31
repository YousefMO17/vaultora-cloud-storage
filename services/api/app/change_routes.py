"""HTTP routes for clients that keep their own copy: what changed, and was my request done?"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from .folder_routes import FolderOut
from .owners import CurrentOwner
from .schemas import FileOut, PageSize

router = APIRouter(prefix="/api")


class ChangeOut(BaseModel):
    """One item in its state of now. `file` and `folder` both null: it is gone."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["file", "folder"]
    id: UUID
    file: FileOut | None
    folder: FolderOut | None


class ChangesOut(BaseModel):
    """Save `cursor` together with the items, and send it with the next request."""

    model_config = ConfigDict(from_attributes=True)

    items: list[ChangeOut]
    cursor: str
    more: bool


@router.get("/changes")
def list_changes(
    request: Request, owner: CurrentOwner, cursor: str | None = None, limit: PageSize = 100
) -> ChangesOut:
    found = request.app.state.services.changes.since(owner.id, cursor, limit)
    return ChangesOut.model_validate(found)


@router.get("/operations/{operation_id}")
def get_operation(request: Request, owner: CurrentOwner, operation_id: UUID) -> FileOut:
    """The result of an upload whose answer never arrived. 404: it was not done."""
    record = request.app.state.services.metadata.result_of(owner.id, operation_id)
    return FileOut.model_validate(record)
