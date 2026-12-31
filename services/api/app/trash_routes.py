"""HTTP routes for the trash."""

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from .owners import CurrentOwner
from .schemas import FileOut, PageSize
from .trash import TrashStore

router = APIRouter(prefix="/api/trash")


class TrashOut(BaseModel):
    id: UUID
    original_name: str
    size_bytes: int
    path: list[str]
    deleted_at: datetime
    expires_at: datetime


class Restore(BaseModel):
    """A new name helps when the old one has been taken in the meantime."""

    name: str | None = None


def trash(request: Request) -> TrashStore:
    return request.app.state.services.trash


@router.get("")
def list_trash(
    request: Request,
    response: Response,
    owner: CurrentOwner,
    cursor: str | None = None,
    limit: PageSize = 100,
) -> list[TrashOut]:
    page = trash(request).list(owner.id, cursor, limit)
    if page.next_cursor:
        response.headers["X-Next-Cursor"] = page.next_cursor
    keep = timedelta(seconds=request.app.state.settings.trash_keep_seconds)
    return [
        TrashOut(
            id=file.id,
            original_name=file.original_name,
            size_bytes=file.size_bytes,
            path=file.deleted_path,
            deleted_at=file.deleted_at,
            expires_at=file.deleted_at + keep,
        )
        for file in page.items
    ]


@router.post("/{file_id}/restore")
def restore_file(
    request: Request, owner: CurrentOwner, file_id: UUID, wanted: Restore | None = None
) -> FileOut:
    name = wanted.name if wanted else None
    return FileOut.model_validate(trash(request).restore(owner.id, file_id, name))


@router.delete("/{file_id}", status_code=204)
def forget_file(request: Request, owner: CurrentOwner, file_id: UUID) -> None:
    """Without a way back inside this service."""
    trash(request).forget(owner.id, file_id)
