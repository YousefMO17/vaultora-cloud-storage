"""Limits that protect the server's own memory and temporary space."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from starlette.datastructures import State

from .errors import LengthRequired, ServerBusy, UploadTooLarge

# Room for the multipart boundaries and part headers around the file bytes.
MULTIPART_OVERHEAD_BYTES = 16 * 1024


def check_declared_length(request: Request, max_upload_bytes: int) -> None:
    """Refuse an oversized upload before the framework reads its body."""
    declared = request.headers.get("content-length")
    if declared is None or not declared.isdigit():
        raise LengthRequired("Uploads must declare a Content-Length.")
    if int(declared) > max_upload_bytes + MULTIPART_OVERHEAD_BYTES:
        raise UploadTooLarge(f"The file is larger than {max_upload_bytes} bytes.")


@contextmanager
def upload_slot(state: State) -> Iterator[None]:
    """Hold one of a few places. Small uploads wait in /tmp, parts wait in memory."""
    if state.active_uploads >= state.settings.max_parallel_uploads:
        raise ServerBusy("Too many uploads at once. Try again shortly.")
    state.active_uploads += 1
    try:
        yield
    finally:
        state.active_uploads -= 1
