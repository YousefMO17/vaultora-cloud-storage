"""A disposable copy of the real stack, isolated from the learner's own lab."""

import hashlib
import json
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PART = 5 * 1024 * 1024  # The smallest part the S3 protocol allows.


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Lab:
    """Own project name, port, passwords and volumes. Removed after the tests."""

    def __init__(self) -> None:
        self.project = f"vaultora-test-{secrets.token_hex(4)}"
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.http = httpx.Client(base_url=self.url, timeout=30)
        self._env = os.environ | {
            "VAULTORA_BIND": "127.0.0.1",
            "VAULTORA_PORT": str(self.port),
            "POSTGRES_ADMIN_PASSWORD": secrets.token_hex(16),
            "POSTGRES_APP_PASSWORD": secrets.token_hex(16),
            "S3_ACCESS_KEY": secrets.token_hex(16),
            "S3_SECRET_KEY": secrets.token_hex(16),
            "MAX_UPLOAD_BYTES": "1048576",
            "PART_BYTES": str(PART),
            "RECEIVE_TIMEOUT_SECONDS": "3",
            # The worker sleeps through the tests. They start its rounds themselves.
            "WORKER_INTERVAL_SECONDS": "3600",
        }

    def compose(self, *args: str, check: bool = True) -> str:
        result = subprocess.run(
            ["docker", "compose", "--project-name", self.project, *args],
            cwd=ROOT,
            env=self._env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if check and result.returncode != 0:
            raise RuntimeError(f"compose {args} failed:\n{result.stdout}\n{result.stderr}")
        return result.stdout

    def up(self) -> None:
        self.compose("up", "--detach", "--build", "--wait")

    def wait_until_ready(self, seconds: float = 30) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if self.http.get("/health/ready").status_code == 200:
                    return
            except httpx.TransportError:
                pass  # The container is up, but its process does not listen yet.
            time.sleep(0.5)
        raise AssertionError("the API did not become ready again")

    def destroy(self) -> None:
        self.http.close()
        self.compose("down", "--volumes")

    def sql(self, statement: str, user: str = "vaultora_admin", check: bool = True) -> str:
        return self.compose(
            "exec", "-T", "db", "psql", "-U", user, "-d", "vaultora", "-At", "-c", statement,
            check=check,
        ).strip()  # fmt: skip

    def docker(self, *args: str) -> str:
        return subprocess.run(
            ["docker", *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    def _in_api(self, expression: str, *args: str):
        """Evaluate one expression inside the API container, with its own settings."""
        code = (
            "import json, sys; from app.config import load_settings;"
            "from app.services import build_services;"
            "s = load_settings(); store = build_services(s).objects;"
            "client, bucket, args = store._client, s.s3_bucket, sys.argv[1:];"
            f"print(json.dumps({expression}, default=str))"
        )
        return json.loads(self.compose("exec", "-T", "api", "python", "-c", code, *args))

    def object_keys(self) -> set[str]:
        listing = "client.list_objects_v2(Bucket=bucket).get('Contents', [])"
        return set(self._in_api(f"[item['Key'] for item in {listing}]"))

    def delete_object(self, key: str) -> None:
        self._in_api("store.delete(args[0])", key)

    def unfinished_storage(self) -> dict[str, str]:
        """Object key and storage id of every multipart upload the store still holds."""
        return self._in_api("{key: storage_id for key, storage_id, _ in store.unfinished()}")

    def discard_storage(self, upload_id: str) -> None:
        key = f"files/{upload_id}"
        self._in_api("store.discard_parts(*args)", key, self.unfinished_storage()[key])

    def create_unknown_storage(self, key: str) -> None:
        self._in_api("store.start_parts(args[0])", key)

    def run_worker(self, idle_seconds: int = 86400, check: bool = True) -> str:
        """One housekeeping round, right now."""
        return self.compose(
            "exec", "-T", "-e", f"UPLOAD_IDLE_SECONDS={idle_seconds}",
            "worker", "python", "-m", "app.worker", "--once",
            check=check,
        )  # fmt: skip

    def start_upload(self, name: str, content: bytes) -> dict:
        answer = self.http.post("/api/uploads", json={"name": name, "size_bytes": len(content)})
        assert answer.status_code == 201, answer.text
        return answer.json()

    def put_part(
        self, upload: dict, content: bytes, number: int, claimed: str | None = None
    ) -> httpx.Response:
        start = (number - 1) * upload["part_bytes"]
        piece = content[start : start + upload["part_bytes"]]
        return self.http.put(
            f"/api/uploads/{upload['id']}/parts/{number}",
            content=piece,
            headers={"X-Part-SHA256": claimed or sha(piece)},
        )

    def complete(self, upload: dict) -> httpx.Response:
        return self.http.post(f"/api/uploads/{upload['id']}/complete")

    def events(self, request_id: str) -> list[dict]:
        """Every API log line that carries this request id."""
        lines = self.compose("logs", "api", "--no-log-prefix").splitlines()
        parsed = [json.loads(line) for line in lines if line.startswith("{")]
        return [line for line in parsed if line["request_id"] == request_id]

    def upload(self, name: str, content: bytes) -> httpx.Response:
        return self.http.post("/api/files", files={"file": (name, content, "text/plain")})
