"""S3-compatible object store access: the file bytes themselves."""

from collections.abc import Iterator
from datetime import datetime
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .errors import DependencyUnavailable, ObjectMissing

CHUNK_BYTES = 64 * 1024


def _is_missing(exc: ClientError) -> bool:
    return exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404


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
            if not _is_missing(exc):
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
            if _is_missing(exc):
                raise ObjectMissing(
                    "The file is listed, but its bytes are missing from storage."
                ) from exc
            raise DependencyUnavailable("The object store is unavailable.") from exc
        except BotoCoreError as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc
        return self._chunks(response["Body"])

    @staticmethod
    def _chunks(body) -> Iterator[bytes]:
        try:
            yield from body.iter_chunks(CHUNK_BYTES)
        except BotoCoreError as exc:
            # The store stopped answering in the middle of the object.
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def start_parts(self, key: str) -> str:
        """Open a multipart upload. Nothing is visible under the key yet."""
        try:
            return self._client.create_multipart_upload(Bucket=self._bucket, Key=key)["UploadId"]
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def put_part(self, key: str, storage_id: str, number: int, body: bytes | bytearray) -> None:
        """Store one part. Sending the same number again replaces it."""
        try:
            self._client.upload_part(
                Bucket=self._bucket, Key=key, UploadId=storage_id, PartNumber=number, Body=body
            )
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def join_parts(self, key: str, storage_id: str) -> None:
        """Turn the stored parts into one object. Safe to repeat after a lost reply."""
        try:
            pages = self._client.get_paginator("list_parts").paginate(
                Bucket=self._bucket, Key=key, UploadId=storage_id
            )
            parts = [
                {"PartNumber": part["PartNumber"], "ETag": part["ETag"]}
                for page in pages
                for part in page.get("Parts", [])
            ]
            self._client.complete_multipart_upload(
                Bucket=self._bucket,
                Key=key,
                UploadId=storage_id,
                MultipartUpload={"Parts": parts},
            )
        except ClientError as exc:
            # The store forgets a multipart upload once it is joined. The caller
            # reads the object next, which tells "already joined" from "lost".
            if not _is_missing(exc):
                raise DependencyUnavailable("The object store is unavailable.") from exc
        except BotoCoreError as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def discard_parts(self, key: str, storage_id: str) -> None:
        """Free the space of unfinished parts. Repeating it is harmless."""
        try:
            self._client.abort_multipart_upload(Bucket=self._bucket, Key=key, UploadId=storage_id)
        except ClientError as exc:
            if not _is_missing(exc):
                raise DependencyUnavailable("The object store is unavailable.") from exc
        except BotoCoreError as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def unfinished(self) -> list[tuple[str, str, datetime]]:
        """Key, storage id and start time of every multipart upload still open."""
        try:
            pages = self._client.get_paginator("list_multipart_uploads").paginate(
                Bucket=self._bucket
            )
            return [
                (item["Key"], item["UploadId"], item["Initiated"])
                for page in pages
                for item in page.get("Uploads", [])
            ]
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def stored(self) -> Iterator[tuple[str, int, datetime]]:
        """Key, size and last change of every complete object, page by page."""
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(Bucket=self._bucket)
            for page in pages:
                for item in page.get("Contents", []):
                    yield item["Key"], item["Size"], item["LastModified"]
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def size_of(self, key: str) -> int | None:
        """The size of one object, or None when it does not exist."""
        try:
            return self._client.head_object(Bucket=self._bucket, Key=key)["ContentLength"]
        except ClientError as exc:
            if _is_missing(exc):
                return None
            raise DependencyUnavailable("The object store is unavailable.") from exc
        except BotoCoreError as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc

    def ping(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailable("The object store is unavailable.") from exc
