"""Everything a device says to the server, over plain HTTP."""

import hashlib
import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

CHUNK_BYTES = 64 * 1024
# The server takes more than this only in parts.
SMALL_BYTES = 8 * 1024 * 1024


class Offline(Exception):
    """No answer, or a server that cannot work right now. The outcome is UNKNOWN: ask later."""


class Refused(Exception):
    """A clear no. Sending the same request again would get the same answer."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class Api:
    def __init__(self, server: str, owner: str, name: str = "", timeout: float = 30) -> None:
        self.small_bytes = SMALL_BYTES
        # The vault is on this computer. A proxy from the environment has no business here.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._server = server.rstrip("/")
        self._name = name[:100]
        self._cookie = f"vaultora_owner={owner}"
        self._timeout = timeout

    def _open(self, method: str, path: str, body=None, headers=None):
        request = urllib.request.Request(  # noqa: S310  The address comes from the user.
            self._server + path,
            method=method,
            data=body,
            headers={"Cookie": self._cookie} | (headers or {}),
        )
        try:
            return self._opener.open(request, timeout=self._timeout)
        except urllib.error.HTTPError as answer:
            with answer:
                error = _error_of(answer)
            if answer.code in (408, 429, 502, 503, 504):
                raise Offline(error["message"]) from None
            raise Refused(answer.code, error["code"], error["message"]) from None
        except (OSError, http.client.HTTPException) as exc:
            raise Offline(f"The server cannot be reached ({type(exc).__name__}).") from exc

    def _json(self, method: str, path: str, body=None, headers=None):
        with self._open(method, path, body, headers) as answer:
            try:
                text = answer.read()
            except (OSError, http.client.HTTPException) as exc:
                raise Offline("The answer broke off.") from exc
        return json.loads(text) if text else None

    def _send(self, method: str, path: str, value: dict):
        return self._json(
            method, path, json.dumps(value).encode(), {"Content-Type": "application/json"}
        )

    # Reading

    def changes(self, cursor: str | None) -> dict:
        query = {"limit": 200} | ({"cursor": cursor} if cursor else {})
        return self._json("GET", f"/api/changes?{urlencode(query)}")

    def result_of(self, operation_id: str) -> dict:
        return self._json("GET", f"/api/operations/{operation_id}")

    def download(self, file_id: str, version: int, target: Path) -> str:
        """Write one exact version to `target` and return the SHA-256 of what arrived."""
        digest = hashlib.sha256()
        with (
            self._open("GET", f"/api/files/{file_id}/content?version={version}") as answer,
            target.open("wb") as out,
        ):
            try:
                while chunk := answer.read(CHUNK_BYTES):
                    digest.update(chunk)
                    out.write(chunk)
            except (OSError, http.client.HTTPException) as exc:
                raise Offline("The download broke off.") from exc
        return digest.hexdigest()

    # Changing

    def create_folder(self, name: str, parent_id: str | None) -> dict:
        return self._send("POST", "/api/folders", {"name": name, "parent_id": parent_id})

    def delete_folder(self, folder_id: str) -> None:
        self._json("DELETE", f"/api/folders/{folder_id}")

    def place_file(self, file_id: str, name: str, folder_id: str | None) -> dict:
        return self._send("PATCH", f"/api/files/{file_id}", {"name": name, "folder_id": folder_id})

    def delete_file(self, file_id: str, version: int) -> None:
        """Only if this is still the current version."""
        self._json("DELETE", f"/api/files/{file_id}?version={version}")

    def upload(
        self, name: str, folder_id: str | None, data: bytes, operation_id: str, base: str
    ) -> dict:
        """`base` is what this content was edited from: "new", or a file id and its version."""
        query = {"base": base, "device": self._name}
        query |= {"folder_id": folder_id} if folder_id else {}
        boundary = uuid4().hex
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        )
        return self._json(
            "POST",
            f"/api/files?{urlencode(query)}",
            head.encode() + data + f"\r\n--{boundary}--\r\n".encode(),
            {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Idempotency-Key": operation_id,
            },
        )

    # Large files. The id of the upload does what the operation id does for small ones.

    def start_upload(self, name: str, folder_id: str | None, size: int, base: str) -> dict:
        wanted = {"name": name, "size_bytes": size, "folder_id": folder_id}
        return self._send("POST", "/api/uploads", wanted | {"base": base, "device": self._name})

    def get_upload(self, upload_id: str) -> dict:
        return self._json("GET", f"/api/uploads/{upload_id}")

    def send_parts(self, upload: dict, source: Path) -> Iterator[int]:
        """Send what the server does not have yet. Yields the number of each part sent."""
        arrived = {part["number"] for part in upload["parts"]}
        with source.open("rb") as file:
            for number in range(1, upload["part_count"] + 1):
                if number in arrived:
                    continue
                file.seek((number - 1) * upload["part_bytes"])
                piece = file.read(upload["part_bytes"])
                self._json(
                    "PUT",
                    f"/api/uploads/{upload['id']}/parts/{number}",
                    piece,
                    {"X-Part-SHA256": hashlib.sha256(piece).hexdigest()},
                )
                yield number

    def cancel_upload(self, upload_id: str) -> None:
        self._json("DELETE", f"/api/uploads/{upload_id}")

    def complete(self, upload_id: str) -> dict:
        return self._json("POST", f"/api/uploads/{upload_id}/complete")

    # Conflicts

    def conflicts(self) -> list[dict]:
        return self._json("GET", "/api/conflicts")

    def resolve(self, conflict_id: str, decision: dict) -> dict:
        return self._send("POST", f"/api/conflicts/{conflict_id}/resolve", decision)


def _error_of(answer) -> dict:
    try:
        return json.loads(answer.read())["error"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return {"code": f"http_{answer.code}", "message": f"The server answered {answer.code}."}
