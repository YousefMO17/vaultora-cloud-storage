"""The file journey: the order of writes and what happens when one fails."""

import hashlib
import logging
from collections.abc import Iterator
from typing import BinaryIO
from uuid import UUID, uuid4

from .errors import DependencyUnavailable, FileNotFound, InvalidUpload, UploadTooLarge
from .metadata import FileRecord, MetadataStore
from .objects import CHUNK_BYTES, ObjectStore

log = logging.getLogger("vaultora")


def clean_name(raw: str | None) -> str:
    """Keep a display name only. It is never used as a path or an object key."""
    name = (raw or "").replace("\\", "/").split("/")[-1].strip()
    if not name or name in {".", ".."}:
        raise InvalidUpload("Choose a file that has a name.")
    if len(name) > 255:
        raise InvalidUpload("The file name is longer than 255 characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise InvalidUpload("The file name contains control characters.")
    return name


def measure(body: BinaryIO, max_bytes: int) -> tuple[int, str]:
    """Read once to get the size and SHA-256, then rewind to the start."""
    digest = hashlib.sha256()
    size = 0
    while chunk := body.read(CHUNK_BYTES):
        size += len(chunk)
        if size > max_bytes:
            raise UploadTooLarge(f"The file is larger than {max_bytes} bytes.")
        digest.update(chunk)
    body.seek(0)
    return size, digest.hexdigest()


class FileService:
    def __init__(self, metadata: MetadataStore, objects: ObjectStore, max_bytes: int) -> None:
        self._metadata = metadata
        self._objects = objects
        self._max_bytes = max_bytes

    def upload(self, raw_name: str | None, content_type: str | None, body: BinaryIO) -> FileRecord:
        """Store bytes first, metadata second, so a listed file has its bytes."""
        name = clean_name(raw_name)
        size, sha256 = measure(body, self._max_bytes)
        file_id = uuid4()
        object_key = f"files/{file_id}"

        self._objects.put(object_key, body, size)
        log.info("object_stored", extra={"file_id": str(file_id), "size_bytes": size})
        try:
            record = self._metadata.insert(
                file_id=file_id,
                original_name=name,
                object_key=object_key,
                size_bytes=size,
                sha256=sha256,
                content_type=content_type or "application/octet-stream",
            )
        except Exception:
            self._compensate(file_id, object_key)
            raise
        log.info("metadata_committed", extra={"file_id": str(file_id)})
        return record

    def _compensate(self, file_id: UUID, object_key: str) -> None:
        """Delete the new object only when its row is known not to exist.

        A lost connection during COMMIT leaves the outcome unknown. Deleting
        then could destroy the bytes of a committed file, so an unknown outcome
        keeps the object as a possible orphan.
        """
        try:
            if self._metadata.get(file_id) is None:
                self._objects.delete(object_key)
                log.warning("upload_compensated", extra={"file_id": str(file_id)})
            else:
                log.warning("commit_succeeded_late", extra={"file_id": str(file_id)})
        except DependencyUnavailable:
            log.error("orphan_possible", extra={"file_id": str(file_id)})

    def list(self) -> list[FileRecord]:
        return self._metadata.list_recent()

    def download(self, file_id: UUID) -> tuple[FileRecord, Iterator[bytes]]:
        record = self._metadata.get(file_id)
        if record is None:
            raise FileNotFound("No file has this id.")
        return record, self._objects.open(record.object_key)
