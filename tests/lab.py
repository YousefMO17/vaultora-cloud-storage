"""A disposable copy of the real stack, isolated from the learner's own lab."""

import json
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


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
            if self.http.get("/health/ready").status_code == 200:
                return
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

    def object_keys(self) -> set[str]:
        """List the bucket from inside the API container, using its own settings."""
        return set(json.loads(self._run_in_api("list")))

    def delete_object(self, key: str) -> None:
        self._run_in_api("delete", key)

    def _run_in_api(self, action: str, key: str = "") -> str:
        code = (
            "import json, sys; from app.config import load_settings;"
            "from app.objects import ObjectStore; s = load_settings();"
            "store = ObjectStore(s.s3_endpoint, s.s3_access_key, s.s3_secret_key, s.s3_bucket);"
            "action, key = sys.argv[1:3];"
            "page = store._client.list_objects_v2(Bucket=s.s3_bucket) if action == 'list' "
            "else store.delete(key);"
            "print(json.dumps([o['Key'] for o in page.get('Contents', [])] if page else []))"
        )
        return self.compose("exec", "-T", "api", "python", "-c", code, action, key)

    def events(self, request_id: str) -> list[dict]:
        """Every API log line that carries this request id."""
        lines = self.compose("logs", "api", "--no-log-prefix").splitlines()
        parsed = [json.loads(line) for line in lines if line.startswith("{")]
        return [line for line in parsed if line["request_id"] == request_id]

    def upload(self, name: str, content: bytes) -> httpx.Response:
        return self.http.post("/api/files", files={"file": (name, content, "text/plain")})
