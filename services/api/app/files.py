"""The file journey: the order of writes and what happens when one fails."""

import hashlib
import logging
from collections.abc import Iterator
from typing import BinaryIO
from uuid import UUID, uuid4

from .errors import DependencyUnavailable, InvalidUpload, UploadTooLarge
from .folders import FolderStore, check_name
from .metadata import Base, FileRecord, MetadataStore
from .objects import CHUNK_BYTES, ObjectStore
from .paging import Page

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
    def __init__(
        self,
        metadata: MetadataStore,
        folders: FolderStore,
        objects: ObjectStore,
        max_bytes: int,
    ) -> None:
        self._metadata = metadata
        self._folders = folders
        self._objects = objects
        self._max_bytes = max_bytes

    def upload(
        self,
        owner_id: UUID,
        folder_id: UUID | None,
        raw_name: str | None,
        content_type: str | None,
        body: BinaryIO,
        operation_id: UUID | None = None,
        base: Base | None = None,
        device: str = "",
    ) -> FileRecord:
        """Store bytes first, metadata second, so a listed file has its bytes.

        A repeated operation id returns the first result and publishes nothing new.
        """
        name = clean_name(raw_name)
        if folder_id is not None:
            self._folders.path(owner_id, folder_id)  # Refuse before storing any byte.
        size, sha256 = measure(body, self._max_bytes)
        # A key of its own for every upload. New bytes never overwrite old ones.
        object_key = f"files/{uuid4()}"

        self._objects.put(object_key, body, size)
        log.info("object_stored", extra={"object_key": object_key, "size_bytes": size})
        try:
            record = self._metadata.publish(
                owner_id=owner_id,
                folder_id=folder_id,
                original_name=name,
                object_key=object_key,
                size_bytes=size,
                sha256=sha256,
                content_type=content_type or "application/octet-stream",
                operation_id=operation_id,
                base=base,
                device=device,
            )
        except Exception:
            self._compensate(object_key)
            raise
        if record.object_key != object_key:
            log.info("operation_repeated", extra={"file_id": str(record.id)})
            self._compensate(object_key)  # The first request has stored these bytes already.
            return record
        log.info(
            "conflict_kept" if record.conflict_of else "metadata_committed",
            extra={"file_id": str(record.id), "version": record.version, "object_key": object_key},
        )
        return record

    def _compensate(self, object_key: str) -> None:
        """Delete the new object only when its row is known not to exist.

        A lost connection during COMMIT leaves the outcome unknown. Deleting
        then could destroy the bytes of a committed file, so an unknown outcome
        keeps the object as a possible orphan.
        """
        try:
            if not self._metadata.is_referenced(object_key):
                self._objects.delete(object_key)
                log.warning("upload_compensated", extra={"object_key": object_key})
            else:
                log.warning("commit_succeeded_late", extra={"object_key": object_key})
        except DependencyUnavailable:
            log.error("orphan_possible", extra={"object_key": object_key})

    def list(
        self, owner_id: UUID, folder_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[FileRecord]:
        if folder_id is not None:
            self._folders.path(owner_id, folder_id)  # An unknown folder is not an empty one.
        return self._metadata.list_folder(owner_id, folder_id, cursor, limit)

    def change(self, owner_id: UUID, file_id: UUID, changes: dict) -> FileRecord:
        """Rename, move, or both. `changes` holds only what the client sent."""
        columns = {}
        if "name" in changes:
            columns["original_name"] = check_name(changes["name"])
        if "folder_id" in changes:
            columns["folder_id"] = changes["folder_id"]
        record = self._metadata.change(owner_id, file_id, columns)
        log.info("file_changed", extra={"file_id": str(file_id)})
        return record

    def download(
        self, owner_id: UUID, file_id: UUID, version: int | None = None
    ) -> tuple[FileRecord, Iterator[bytes]]:
        record = self._metadata.get(owner_id, file_id, version)
        return record, self._objects.open(record.object_key)
