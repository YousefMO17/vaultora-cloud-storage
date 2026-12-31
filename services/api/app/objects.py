"""S3-compatible object store access: the file bytes themselves."""

from collections.abc import Iterator
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .errors import DependencyUnavailable, ObjectMissing

CHUNK_BYTES = 64 * 1024


class ObjectStore:
    def __init__(self, endpoint: str, access_key: str, secret_key: str, bucket: str) -> None:
        self._bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="us-east-1",
            config=Config(
                connect_timeout=2,
                read_timeout=10,
                retries={"total_max_attempts": 2},
                s3={"addressing_style": "path"},
            ),
        )

    def ensure_bucket(self) -> None:
        """Create the bucket on first run. Safe to call on every start."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            self._client.create_bucket(Bucket=self._bucket)

    def put(self, key: str, body: BinaryIO, size_bytes: int) -> None:
        try:
            self._client.put_object(
                Bucket=self._bucket, Key=key, Body=body, ContentLength=size_bytes
            )
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def open(self, key: str) -> Iterator[bytes]:
        """Fetch the object now, then hand back its bytes chunk by chunk."""
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise ObjectMissing(
                    "The file is listed, but its bytes are missing from storage."
                ) from exc
            raise DependencyUnavailable("The object store is unavailable.") from exc
        except BotoCoreError as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc
        return response["Body"].iter_chunks(CHUNK_BYTES)

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def ping(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc
