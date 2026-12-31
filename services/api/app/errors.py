"""Errors the API can explain to a client without leaking internals."""


class VaultoraError(Exception):
    """Base error: an HTTP status, a stable code and a safe message."""

    status = 500
    code = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class InvalidUpload(VaultoraError):
    status = 400
    code = "invalid_upload"


class LengthRequired(VaultoraError):
    status = 411
    code = "length_required"


class UploadTooLarge(VaultoraError):
    status = 413
    code = "upload_too_large"


class ServerBusy(VaultoraError):
    """Every upload place is taken. The request itself was fine."""

    status = 503
    code = "server_busy"


class FileNotFound(VaultoraError):
    status = 404
    code = "file_not_found"


class VersionNotFound(VaultoraError):
    status = 404
    code = "version_not_found"


class AlreadyCurrent(VaultoraError):
    status = 409
    code = "already_current"


class ObjectMissing(VaultoraError):
    """Metadata exists but the bytes do not: our data is inconsistent."""

    status = 500
    code = "object_missing"


class UnknownOwner(VaultoraError):
    status = 400
    code = "unknown_owner"


class InvalidName(VaultoraError):
    status = 400
    code = "invalid_name"


class InvalidCursor(VaultoraError):
    status = 400
    code = "invalid_cursor"


class CursorExpired(VaultoraError):
    """The cursor was real once. The client has to read everything again."""

    status = 410
    code = "cursor_expired"


class OperationNotFound(VaultoraError):
    status = 404
    code = "operation_not_found"


class ConflictNotFound(VaultoraError):
    status = 404
    code = "conflict_not_found"


class VersionChanged(VaultoraError):
    """The client decided about a version that is not the current one any more."""

    status = 409
    code = "version_changed"


class FolderNotFound(VaultoraError):
    """Also the answer for a folder of someone else: its existence is not our news to tell."""

    status = 404
    code = "folder_not_found"


class NameTaken(VaultoraError):
    status = 409
    code = "name_taken"


class FolderNotEmpty(VaultoraError):
    status = 409
    code = "folder_not_empty"


class FolderLoop(VaultoraError):
    status = 409
    code = "folder_loop"


class SchemaMismatch(VaultoraError):
    """The tables are older or newer than the code. Only seen at startup."""

    code = "schema_mismatch"


class UploadNotFound(VaultoraError):
    status = 404
    code = "upload_not_found"


class UploadClosed(VaultoraError):
    """The upload was completed, cancelled or expired. Its state refuses this step."""

    status = 409
    code = "upload_closed"


class UploadIncomplete(VaultoraError):
    status = 409
    code = "upload_incomplete"


class PartDamaged(VaultoraError):
    """The bytes that arrived are not the bytes the client hashed."""

    status = 422
    code = "part_damaged"


class ReceiveTimeout(VaultoraError):
    """The client holds an upload place but sends too slowly."""

    status = 408
    code = "receive_timeout"


class ClientGone(VaultoraError):
    """The client paused or lost its connection. Nobody reads this answer.

    499 is not an official status. Nginx made it common for exactly this case.
    It keeps a user's pause out of the server errors.
    """

    status = 499
    code = "client_gone"


class VerificationFailed(VaultoraError):
    """The assembled object differs from the parts that were accepted."""

    status = 500
    code = "verification_failed"


class DependencyUnavailable(VaultoraError):
    """PostgreSQL or the object store did not answer. Retrying may help."""

    status = 503
    code = "dependency_unavailable"
