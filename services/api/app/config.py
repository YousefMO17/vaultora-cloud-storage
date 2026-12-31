"""Settings read once from environment variables when the process starts."""

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    max_upload_bytes: int
    max_parallel_uploads: int


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Build Settings, naming every missing variable in one error."""
    required = ("DATABASE_URL", "S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_BUCKET")
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise RuntimeError(f"Missing required settings: {', '.join(missing)}")

    max_upload_bytes = int(env.get("MAX_UPLOAD_BYTES", "10485760"))
    if max_upload_bytes <= 0:
        raise RuntimeError("MAX_UPLOAD_BYTES must be a positive number of bytes")
    max_parallel_uploads = int(env.get("MAX_PARALLEL_UPLOADS", "5"))
    if max_parallel_uploads <= 0:
        raise RuntimeError("MAX_PARALLEL_UPLOADS must be a positive number")

    return Settings(
        database_url=env["DATABASE_URL"],
        s3_endpoint=env["S3_ENDPOINT"],
        s3_access_key=env["S3_ACCESS_KEY"],
        s3_secret_key=env["S3_SECRET_KEY"],
        s3_bucket=env["S3_BUCKET"],
        max_upload_bytes=max_upload_bytes,
        max_parallel_uploads=max_parallel_uploads,
    )
