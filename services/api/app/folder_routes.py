"""HTTP routes for folders and owners."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict

from .folders import FolderStore
from .owners import CurrentOwner
from .schemas import Changes, PageSize

router = APIRouter(prefix="/api")


class FolderIn(BaseModel):
    name: str
    parent_id: UUID | None = None


class FolderChange(Changes):
    name: str | None = None
    parent_id: UUID | None = None


class FolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    parent_id: UUID | None
    name: str
    created_at: datetime


class OwnersOut(BaseModel):
    current: str
    owners: list[str]


def folders(request: Request) -> FolderStore:
    return request.app.state.services.folders


@router.get("/owners")
def list_owners(request: Request, owner: CurrentOwner) -> OwnersOut:
    names = [found.name for found in request.app.state.services.owners.list()]
    return OwnersOut(current=owner.name, owners=names)


@router.post("/folders", status_code=201)
def create_folder(request: Request, owner: CurrentOwner, wanted: FolderIn) -> FolderOut:
    folder = folders(request).create(owner.id, wanted.parent_id, wanted.name)
    return FolderOut.model_validate(folder)


@router.get("/folders")
def list_folders(
    request: Request,
    response: Response,
    owner: CurrentOwner,
    parent_id: UUID | None = None,
    cursor: str | None = None,
    limit: PageSize = 100,
) -> list[FolderOut]:
    page = folders(request).list(owner.id, parent_id, cursor, limit)
    if page.next_cursor:
        response.headers["X-Next-Cursor"] = page.next_cursor
    return [FolderOut.model_validate(folder) for folder in page.items]


@router.get("/folders/{folder_id}/path")
def folder_path(request: Request, owner: CurrentOwner, folder_id: UUID) -> list[FolderOut]:
    """From the top level down to this folder. The page draws its breadcrumb from it."""
    found = folders(request).path(owner.id, folder_id)
    return [FolderOut.model_validate(folder) for folder in found]


@router.patch("/folders/{folder_id}")
def change_folder(
    request: Request, owner: CurrentOwner, folder_id: UUID, change: FolderChange
) -> FolderOut:
    changed = folders(request).change(owner.id, folder_id, change.sent())
    return FolderOut.model_validate(changed)


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(
    request: Request, owner: CurrentOwner, folder_id: UUID, with_contents: bool = False
) -> None:
    """Refuses a folder that is not empty, unless the client says it knows."""
    if with_contents:
        request.app.state.services.trash.put_folder(owner.id, folder_id)
    else:
        folders(request).delete(owner.id, folder_id)
