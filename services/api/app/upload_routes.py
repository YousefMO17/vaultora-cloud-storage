"""HTTP routes for large uploads."""

import asyncio
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict
from starlette.requests import ClientDisconnect

from .errors import ClientGone, InvalidUpload, LengthRequired, ReceiveTimeout
from .limits import upload_slot
from .owners import CurrentOwner
from .schemas import BaseText, DeviceName, FileOut
from .uploads import UploadService

router = APIRouter(prefix="/api/uploads")

# A sender may be slow, but not slower than this on average: 16 KiB per second.
SLOWEST_BYTES_PER_SECOND = 16 * 1024


class UploadIn(BaseModel):
    name: str
    size_bytes: int
    content_type: str = ""
    folder_id: UUID | None = None
    base: BaseText | None = None
    device: DeviceName = ""


class PartOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    size_bytes: int
    sha256: str


class UploadOut(BaseModel):
    """What a client needs to continue: the plan, and the parts that arrived."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    folder_id: UUID | None
    original_name: str
    size_bytes: int
    part_bytes: int
    part_count: int
    status: str
    bytes_received: int
    parts: list[PartOut]
    created_at: datetime
    updated_at: datetime


def service(request: Request) -> UploadService:
    return request.app.state.services.uploads


async def receive(request: Request, expected: int, silence_seconds: float) -> bytearray:
    """Read the body into memory, never more than one part, never forever.

    Two clocks run. Every piece that arrives restarts the first one, so a slow
    connection is welcome and a silent one is not. The second one never restarts,
    so nobody can hold a place for hours by sending one byte at a time.
    """
    declared = request.headers.get("content-length")
    if declared is None or not declared.isdigit():
        raise LengthRequired("Parts must declare a Content-Length.")
    if int(declared) != expected:
        raise InvalidUpload(f"This part must be exactly {expected} bytes.")
    body = bytearray()
    now = asyncio.get_running_loop().time
    latest_end = now() + silence_seconds + expected / SLOWEST_BYTES_PER_SECOND
    try:
        async with asyncio.timeout(silence_seconds) as clock:
            async for chunk in request.stream():
                body += chunk
                clock.reschedule(min(now() + silence_seconds, latest_end))
    except TimeoutError as exc:
        raise ReceiveTimeout("The part arrived too slowly. Send it again.") from exc
    except ClientDisconnect as exc:
        raise ClientGone("The client closed the connection.") from exc
    return body


@router.post("", status_code=201)
def start_upload(request: Request, owner: CurrentOwner, wanted: UploadIn) -> UploadOut:
    """A base is compared when the upload is complete. Until then the file may change."""
    record = service(request).start(
        owner.id,
        wanted.folder_id,
        wanted.name,
        wanted.content_type,
        wanted.size_bytes,
        wanted.base,
        wanted.device,
    )
    return UploadOut.model_validate(record)


@router.get("")
def list_uploads(request: Request, owner: CurrentOwner) -> list[UploadOut]:
    records = service(request).list_unfinished(owner.id)
    return [UploadOut.model_validate(record) for record in records]


@router.get("/{upload_id}")
def get_upload(request: Request, owner: CurrentOwner, upload_id: UUID) -> UploadOut:
    return UploadOut.model_validate(service(request).get(owner.id, upload_id))


@router.put("/{upload_id}/parts/{number}")
async def put_part(
    request: Request,
    owner: CurrentOwner,
    upload_id: UUID,
    number: int,
    x_part_sha256: Annotated[str, Header(pattern="^[0-9a-f]{64}$")],
) -> PartOut:
    """The only async route: it waits for the network itself, piece by piece."""
    uploads, settings = service(request), request.app.state.settings
    with upload_slot(request.app.state):
        upload = await run_in_threadpool(uploads.expect_part, owner.id, upload_id, number)
        body = await receive(request, upload.part_size(number), settings.receive_timeout_seconds)
        part = await run_in_threadpool(uploads.store_part, upload, number, body, x_part_sha256)
    return PartOut.model_validate(part)


@router.post("/{upload_id}/complete", status_code=201)
def complete_upload(request: Request, owner: CurrentOwner, upload_id: UUID) -> FileOut:
    return FileOut.model_validate(service(request).complete(owner.id, upload_id))


@router.delete("/{upload_id}", status_code=204)
def cancel_upload(request: Request, owner: CurrentOwner, upload_id: UUID) -> None:
    service(request).cancel(owner.id, upload_id)
