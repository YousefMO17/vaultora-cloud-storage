"""Large uploads: accept parts in any order, survive interruptions, verify at the end."""

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from .errors import (
    DependencyUnavailable,
    InvalidUpload,
    ObjectMissing,
    PartDamaged,
    UploadClosed,
    UploadNotFound,
    UploadTooLarge,
    VerificationFailed,
)
from .files import clean_name
from .folders import FolderStore
from .metadata import FileRecord, MetadataStore
from .objects import ObjectStore
from .upload_store import Part, UploadRecord, UploadStore

log = logging.getLogger("vaultora")


@dataclass(frozen=True)
class Digests:
    parts: list[str]
    whole: str


def digest_in_parts(chunks: Iterable[bytes], part_bytes: int) -> Digests:
    """One pass over the bytes gives the hash of every part and of the whole file."""
    whole, current = hashlib.sha256(), hashlib.sha256()
    parts: list[str] = []
    room = part_bytes
    for chunk in chunks:
        whole.update(chunk)
        view = memoryview(chunk)
        while view:
            piece, view = view[:room], view[room:]
            current.update(piece)
            room -= len(piece)
            if room == 0:
                parts.append(current.hexdigest())
                current, room = hashlib.sha256(), part_bytes
    if room < part_bytes:
        parts.append(current.hexdigest())
    return Digests(parts, whole.hexdigest())


class UploadService:
    def __init__(
        self,
        uploads: UploadStore,
        metadata: MetadataStore,
        folders: FolderStore,
        objects: ObjectStore,
        *,
        max_bytes: int,
        part_bytes: int,
        idle_seconds: int,
    ) -> None:
        self._uploads = uploads
        self._metadata = metadata
        self._folders = folders
        self._objects = objects
        self._max_bytes = max_bytes
        self._part_bytes = part_bytes
        self._idle_seconds = idle_seconds

    def start(
        self,
        owner_id: UUID,
        folder_id: UUID | None,
        raw_name: str,
        content_type: str,
        size_bytes: int,
        base: str | None = None,
        device: str = "",
    ) -> UploadRecord:
        name = clean_name(raw_name)
        if size_bytes <= 0:
            raise InvalidUpload("A large upload needs at least one byte.")
        if size_bytes > self._max_bytes:
            raise UploadTooLarge(f"The file is larger than {self._max_bytes} bytes.")
        if folder_id is not None:
            self._folders.path(owner_id, folder_id)
        upload_id = uuid4()
        # If the insert below fails, this storage id has no row. The worker
        # finds such leftovers by listing the object store.
        storage_id = self._objects.start_parts(f"files/{upload_id}")
        self._uploads.create(
            upload_id=upload_id,
            owner_id=owner_id,
            folder_id=folder_id,
            original_name=name,
            content_type=content_type or "application/octet-stream",
            size_bytes=size_bytes,
            part_bytes=self._part_bytes,
            storage_upload_id=storage_id,
            base=base,
            device=device,
        )
        log.info("upload_started", extra={"file_id": str(upload_id), "size_bytes": size_bytes})
        return self._uploads.get(upload_id)

    def get(self, owner_id: UUID, upload_id: UUID) -> UploadRecord:
        """Every request goes through here. Someone else's upload looks like no upload."""
        upload = self._uploads.get(upload_id)
        if upload.owner_id != owner_id:
            raise UploadNotFound("No upload has this id.")
        return upload

    def list_unfinished(self, owner_id: UUID) -> list[UploadRecord]:
        return self._uploads.list_unfinished(owner_id)

    def expect_part(self, owner_id: UUID, upload_id: UUID, number: int) -> UploadRecord:
        """Check everything that can be checked before reading megabytes."""
        upload = self.get(owner_id, upload_id)
        if upload.status != "open":
            raise UploadClosed(f"This upload is {upload.status}.")
        if not 1 <= number <= upload.part_count:
            raise InvalidUpload(f"Part numbers go from 1 to {upload.part_count}.")
        return upload

    def store_part(
        self, upload: UploadRecord, number: int, body: bytes | bytearray, claimed: str
    ) -> Part:
        """Bytes first, row second. A part without a row is simply sent again."""
        actual = hashlib.sha256(body).hexdigest()
        if actual != claimed:
            raise PartDamaged(f"Part {number} changed on the way. Send it again.")
        self._objects.put_part(upload.object_key, upload.storage_upload_id, number, body)
        part = Part(number, len(body), actual)
        self._uploads.record_part(upload.id, part)
        log.info(
            "part_stored",
            extra={"file_id": str(upload.id), "part": number, "size_bytes": len(body)},
        )
        return part

    def complete(self, owner_id: UUID, upload_id: UUID) -> FileRecord:
        self.get(owner_id, upload_id)
        return self._complete(upload_id)

    def _complete(self, upload_id: UUID) -> FileRecord:
        """Join, read back, verify, publish. Repeating it returns the same file."""
        upload = self._uploads.begin_completion(upload_id)
        if upload.status != "completed":
            self._objects.join_parts(upload.object_key, upload.storage_upload_id)
            whole = self._verify(upload)
            self._uploads.finish(upload, whole)
            log.info("upload_completed", extra={"file_id": str(upload_id)})
        return self._metadata.get_by_key(upload.object_key)

    def _verify(self, upload: UploadRecord) -> str:
        try:
            found = digest_in_parts(self._objects.open(upload.object_key), upload.part_bytes)
        except ObjectMissing:
            found = None
        if found is None or found.parts != [part.sha256 for part in upload.parts]:
            self._uploads.close(upload.id, "failed", allowed=("completing",))
            log.error("verification_failed", extra={"file_id": str(upload.id)})
            raise VerificationFailed("The stored bytes do not match the parts. Upload again.")
        return found.whole

    def cancel(self, owner_id: UUID, upload_id: UUID) -> None:
        """Close first, then free the space. The worker finishes an interrupted cleanup."""
        upload = self.get(owner_id, upload_id)
        if not self._uploads.close(upload_id, "cancelled", allowed=("open",)):
            if self._uploads.get(upload_id).status == "cancelled":
                return
            raise UploadClosed("This upload is already being completed or is closed.")
        log.info("upload_cancelled", extra={"file_id": str(upload_id)})
        try:
            self._clear(upload)
        except DependencyUnavailable:
            log.warning("cleanup_postponed", extra={"file_id": str(upload_id)})

    def _clear(self, upload: UploadRecord) -> None:
        self._objects.discard_parts(upload.object_key, upload.storage_upload_id)
        # A failed upload was already joined, so its parts are now one object.
        self._objects.delete(upload.object_key)
        self._uploads.mark_cleared(upload.id)
        log.info("storage_cleared", extra={"file_id": str(upload.id)})

    def clean_up(self) -> dict[str, int]:
        """One round of housekeeping. Every step is safe to repeat."""
        expired = self._uploads.expire_idle(self._idle_seconds)
        for upload_id in expired:
            log.info("upload_expired", extra={"file_id": str(upload_id)})

        waiting = self._uploads.uncleared()
        for upload in waiting:
            self._clear(upload)

        recovered = 0
        for upload_id in self._uploads.stuck_completing(STUCK_SECONDS):
            try:
                self._complete(upload_id)
                recovered += 1
            except VerificationFailed:
                pass  # Already closed as failed and logged. The next round clears it.

        return {
            "expired": len(expired),
            "cleared": len(waiting),
            "recovered": recovered,
            "unknown": self._discard_unknown(),
        }

    def _discard_unknown(self) -> int:
        """Multipart uploads whose row was never written, for example after a crash."""
        limit = datetime.now(UTC) - timedelta(seconds=self._idle_seconds)
        old = [(key, sid) for key, sid, started in self._objects.unfinished() if started < limit]
        known = self._uploads.known_storage_ids([sid for _, sid in old])
        unknown = [(key, sid) for key, sid in old if sid not in known]
        for key, storage_id in unknown:
            self._objects.discard_parts(key, storage_id)
        return len(unknown)


# A completion normally takes seconds. After this long, its process has died.
STUCK_SECONDS = 300
