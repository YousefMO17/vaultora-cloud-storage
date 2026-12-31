"""HTTP routes for stored files."""

from datetime import datetime
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Header, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from .files import FileService
from .history import HistoryStore
from .metadata import Base
from .owners import CurrentOwner
from .schemas import BaseText, Changes, DeviceName, FileOut, PageSize, VersionNumber

router = APIRouter(prefix="/api/files")


class FileChange(Changes):
    name: str | None = None
    folder_id: UUID | None = None


class VersionOut(BaseModel):
    """replaced_at is null for the current version: nothing has replaced it."""

    model_config = ConfigDict(from_attributes=True)

    number: int
    size_bytes: int
    sha256: str
    created_at: datetime
    replaced_at: datetime | None
    restored_from: int | None


def service(request: Request) -> FileService:
    return request.app.state.services.files


def history(request: Request) -> HistoryStore:
    return request.app.state.services.history


@router.post("", status_code=201)
def upload_file(
    request: Request,
    owner: CurrentOwner,
    file: Annotated[UploadFile, File()],
    folder_id: UUID | None = None,
    base: BaseText | None = None,
    device: DeviceName = "",
    idempotency_key: Annotated[UUID | None, Header()] = None,
) -> FileOut:
    """With an Idempotency-Key, sending the same request again is safe.

    With a base, nothing is replaced that the sender has not seen. If the file has moved on
    since, the bytes are stored next to it, and `conflict_of` in the answer says so.
    """
    record = service(request).upload(
        owner.id,
        folder_id,
        file.filename,
        file.content_type,
        file.file,
        operation_id=idempotency_key,
        base=Base.parse(base),
        device=device,
    )
    return FileOut.model_validate(record)


@router.get("")
def list_files(
    request: Request,
    response: Response,
    owner: CurrentOwner,
    folder_id: UUID | None = None,
    cursor: str | None = None,
    limit: PageSize = 100,
) -> list[FileOut]:
    """The body stays a plain list, so clients of earlier versions keep working."""
    page = service(request).list(owner.id, folder_id, cursor, limit)
    if page.next_cursor:
        response.headers["X-Next-Cursor"] = page.next_cursor
    return [FileOut.model_validate(record) for record in page.items]


@router.patch("/{file_id}")
def change_file(
    request: Request, owner: CurrentOwner, file_id: UUID, change: FileChange
) -> FileOut:
    return FileOut.model_validate(service(request).change(owner.id, file_id, change.sent()))


@router.delete("/{file_id}", status_code=204)
def delete_file(
    request: Request, owner: CurrentOwner, file_id: UUID, version: VersionNumber | None = None
) -> None:
    """Into the trash. The bytes and all versions stay until retention ends.

    With a version, only if that is still the current one.
    """
    request.app.state.services.trash.put_file(owner.id, file_id, version)


@router.get("/{file_id}/versions")
def list_versions(
    request: Request,
    response: Response,
    owner: CurrentOwner,
    file_id: UUID,
    cursor: str | None = None,
    limit: PageSize = 100,
) -> list[VersionOut]:
    page = history(request).list(owner.id, file_id, cursor, limit)
    if page.next_cursor:
        response.headers["X-Next-Cursor"] = page.next_cursor
    return [VersionOut.model_validate(version) for version in page.items]


@router.post("/{file_id}/versions/{number}/restore")
def restore_version(
    request: Request, owner: CurrentOwner, file_id: UUID, number: VersionNumber
) -> FileOut:
    return FileOut.model_validate(history(request).restore(owner.id, file_id, number))


@router.get("/{file_id}/content")
def download_file(
    request: Request, owner: CurrentOwner, file_id: UUID, version: VersionNumber | None = None
) -> StreamingResponse:
    record, chunks = service(request).download(owner.id, file_id, version)
    return StreamingResponse(
        chunks,
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(record.size_bytes),
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(record.original_name)}",
            "X-File-SHA256": record.sha256,
        },
    )
