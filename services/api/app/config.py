"""Settings read once from environment variables when the process starts."""

import os
from collections.abc import Mapping
from dataclasses import dataclass

# Limits of the S3 multipart protocol. The last part may be smaller.
SMALLEST_PART_BYTES = 5 * 1024 * 1024
MOST_PARTS = 10_000


@dataclass(frozen=True)
class Settings:
    database_url: str
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    max_upload_bytes: int
    max_parallel_uploads: int
    max_large_upload_bytes: int
    part_bytes: int
    receive_timeout_seconds: int
    upload_idle_seconds: int
    worker_interval_seconds: int
    version_keep_seconds: int
    trash_keep_seconds: int


def positive(env: Mapping[str, str], name: str, default: str) -> int:
    value = int(env.get(name, default))
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive number")
    return value


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Build Settings, naming every missing variable in one error."""
    required = ("DATABASE_URL", "S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_BUCKET")
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise RuntimeError(f"Missing required settings: {', '.join(missing)}")

    part_bytes = positive(env, "PART_BYTES", "8388608")
    if part_bytes < SMALLEST_PART_BYTES:
        raise RuntimeError(f"PART_BYTES must be at least {SMALLEST_PART_BYTES}")
    max_large_upload_bytes = positive(env, "MAX_LARGE_UPLOAD_BYTES", "2147483648")
    if max_large_upload_bytes > part_bytes * MOST_PARTS:
        raise RuntimeError(f"MAX_LARGE_UPLOAD_BYTES needs more than {MOST_PARTS} parts")

    return Settings(
        database_url=env["DATABASE_URL"],
        s3_endpoint=env["S3_ENDPOINT"],
        s3_access_key=env["S3_ACCESS_KEY"],
        s3_secret_key=env["S3_SECRET_KEY"],
        s3_bucket=env["S3_BUCKET"],
        max_upload_bytes=positive(env, "MAX_UPLOAD_BYTES", "10485760"),
        max_parallel_uploads=positive(env, "MAX_PARALLEL_UPLOADS", "5"),
        max_large_upload_bytes=max_large_upload_bytes,
        part_bytes=part_bytes,
        receive_timeout_seconds=positive(env, "RECEIVE_TIMEOUT_SECONDS", "60"),
        upload_idle_seconds=positive(env, "UPLOAD_IDLE_SECONDS", "86400"),
        worker_interval_seconds=positive(env, "WORKER_INTERVAL_SECONDS", "60"),
        version_keep_seconds=positive(env, "VERSION_KEEP_SECONDS", "2592000"),
        trash_keep_seconds=positive(env, "TRASH_KEEP_SECONDS", "2592000"),
    )
