"""HTTP routes for stored files."""

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Request, Response, UploadFile
from fastapi.responses import StreamingResponse

from .files import FileService
from .owners import CurrentOwner
from .schemas import Changes, FileOut, PageSize

router = APIRouter(prefix="/api/files")


class FileChange(Changes):
    name: str | None = None
    folder_id: UUID | None = None


def service(request: Request) -> FileService:
    return request.app.state.services.files


@router.post("", status_code=201)
def upload_file(
    request: Request,
    owner: CurrentOwner,
    file: Annotated[UploadFile, File()],
    folder_id: UUID | None = None,
) -> FileOut:
    record = service(request).upload(
        owner.id, folder_id, file.filename, file.content_type, file.file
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


@router.get("/{file_id}/content")
def download_file(request: Request, owner: CurrentOwner, file_id: UUID) -> StreamingResponse:
    record, chunks = service(request).download(owner.id, file_id)
    return StreamingResponse(
        chunks,
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(record.size_bytes),
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(record.original_name)}",
            "X-File-SHA256": record.sha256,
        },
    )
