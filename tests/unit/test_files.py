"""Write order and failure decisions, checked without any container."""

import hashlib
import io
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.errors import DependencyUnavailable, InvalidUpload, UploadTooLarge
from app.files import FileService, clean_name, measure
from app.metadata import FileRecord

NOTES = b"Hello Youssef"
OWNER = uuid4()


class FakeObjects:
    def __init__(self, calls):
        self.calls = calls
        self.data = {}
        self.fail_put = False

    def put(self, key, body, size_bytes):
        self.calls.append("put")
        if self.fail_put:
            raise DependencyUnavailable("down")
        self.data[key] = body.read()

    def delete(self, key):
        self.calls.append("delete")
        del self.data[key]


class FakeMetadata:
    """publish_error is raised by publish; commits_anyway mimics a lost COMMIT reply."""

    def __init__(self, calls):
        self.calls = calls
        self.rows = {}
        self.publish_error = None
        self.commits_anyway = False
        self.fail_ask = False

    def publish(self, *, object_key, operation_id=None, base=None, device="", **values):
        self.calls.append("publish")
        if self.publish_error is None or self.commits_anyway:
            now = datetime.now(UTC)
            self.rows[object_key] = FileRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                changed_at=now,
                object_key=object_key,
                **values,
            )
        if self.publish_error:
            raise self.publish_error
        return self.rows[object_key]

    def is_referenced(self, object_key):
        self.calls.append("ask")
        if self.fail_ask:
            raise DependencyUnavailable("down")
        return object_key in self.rows


@pytest.fixture
def parts():
    calls = []
    metadata, objects = FakeMetadata(calls), FakeObjects(calls)
    return FileService(metadata, None, objects, max_bytes=100), metadata, objects, calls


def test_upload_writes_bytes_before_metadata(parts):
    service, metadata, objects, calls = parts
    record = service.upload(OWNER, None, "notes.txt", "text/plain", io.BytesIO(NOTES))
    assert calls == ["put", "publish"]
    assert objects.data[record.object_key] == NOTES
    assert record.size_bytes == 13
    assert record.sha256 == hashlib.sha256(NOTES).hexdigest()


def test_failed_object_write_never_reaches_the_database(parts):
    service, metadata, objects, calls = parts
    objects.fail_put = True
    with pytest.raises(DependencyUnavailable):
        service.upload(OWNER, None, "notes.txt", None, io.BytesIO(NOTES))
    assert calls == ["put"]
    assert metadata.rows == {}


def test_rejected_row_deletes_the_new_object(parts):
    service, metadata, objects, calls = parts
    metadata.publish_error = ValueError("constraint")
    with pytest.raises(ValueError):
        service.upload(OWNER, None, "notes.txt", None, io.BytesIO(NOTES))
    assert calls == ["put", "publish", "ask", "delete"]
    assert objects.data == {}


def test_lost_commit_reply_keeps_the_bytes_of_a_committed_row(parts):
    service, metadata, objects, calls = parts
    metadata.publish_error = DependencyUnavailable("connection lost during COMMIT")
    metadata.commits_anyway = True
    with pytest.raises(DependencyUnavailable):
        service.upload(OWNER, None, "notes.txt", None, io.BytesIO(NOTES))
    assert "delete" not in calls
    assert len(metadata.rows) == len(objects.data) == 1


def test_unknown_commit_outcome_keeps_a_possible_orphan(parts):
    service, metadata, objects, calls = parts
    metadata.publish_error = DependencyUnavailable("down")
    metadata.fail_ask = True
    with pytest.raises(DependencyUnavailable):
        service.upload(OWNER, None, "notes.txt", None, io.BytesIO(NOTES))
    assert "delete" not in calls
    assert len(objects.data) == 1


def test_measure_rewinds_so_the_same_bytes_can_be_stored():
    body = io.BytesIO(NOTES)
    assert measure(body, 100) == (13, hashlib.sha256(NOTES).hexdigest())
    assert body.read() == NOTES


def test_measure_accepts_the_limit_and_rejects_one_byte_more():
    assert measure(io.BytesIO(b"x" * 100), 100)[0] == 100
    with pytest.raises(UploadTooLarge):
        measure(io.BytesIO(b"x" * 101), 100)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("notes.txt", "notes.txt"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\notes.txt", "notes.txt"),
        ("ملاحظات.txt", "ملاحظات.txt"),
    ],
)
def test_clean_name_keeps_only_a_display_name(raw, expected):
    assert clean_name(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "..", "folder/", "a\nb.txt", "x" * 256])
def test_clean_name_rejects_unusable_names(raw):
    with pytest.raises(InvalidUpload):
        clean_name(raw)
