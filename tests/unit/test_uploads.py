"""Part arithmetic, hashing and the order of closing steps, without any container."""

import asyncio
import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.errors import (
    DependencyUnavailable,
    ReceiveTimeout,
    UploadClosed,
    UploadNotFound,
    VerificationFailed,
)
from app.upload_routes import receive
from app.upload_store import Part, UploadRecord
from app.uploads import UploadService, digest_in_parts

OWNER = uuid4()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def record(size, part_bytes=8, parts=()):
    now = datetime.now(UTC)
    return UploadRecord(
        uuid4(), OWNER, None, "big.bin", "x/y", size, part_bytes, "storage-1", "open", 0, False,
        now, now, None, "", parts,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("size", "sizes"),
    [(1, [1]), (7, [7]), (8, [8]), (9, [8, 1]), (16, [8, 8]), (17, [8, 8, 1])],
)
def test_part_plan_covers_every_byte_once(size, sizes):
    upload = record(size)
    assert upload.part_count == len(sizes)
    assert [upload.part_size(n) for n in range(1, upload.part_count + 1)] == sizes


def test_missing_parts_are_found_in_the_middle_too():
    upload = record(30, parts=(Part(1, 8, "a"), Part(3, 8, "c")))
    assert upload.missing_parts() == [2, 4]


@pytest.mark.parametrize("size", [1, 8, 9, 16, 17])
@pytest.mark.parametrize("chunk", [1, 3, 8, 100])
def test_digests_do_not_depend_on_how_the_bytes_are_cut(size, chunk):
    data = bytes(range(size))
    chunks = [data[i : i + chunk] for i in range(0, size, chunk)]
    found = digest_in_parts(chunks, 8)
    assert found.whole == sha(data)
    assert found.parts == [sha(data[i : i + 8]) for i in range(0, size, 8)]


class FakeStore:
    """Keeps one upload in memory and notes the order of calls."""

    def __init__(self, upload, calls):
        self.upload, self.calls, self.finished = upload, calls, None

    def get(self, upload_id):
        return self.upload

    def begin_completion(self, upload_id):
        self.calls.append("begin")
        return self.upload

    def finish(self, upload, sha256):
        self.calls.append("finish")
        self.finished = sha256

    def close(self, upload_id, status, allowed):
        self.calls.append(status)
        if self.upload.status in allowed:
            self.upload = replace(self.upload, status=status)
            return True
        return status == "failed"

    def mark_cleared(self, upload_id):
        self.calls.append("cleared")


class FakeObjects:
    def __init__(self, content, calls):
        self.content, self.calls, self.down = content, calls, False

    def join_parts(self, key, storage_id):
        self.calls.append("join")

    def open(self, key):
        self.calls.append("read back")
        return [self.content]

    def discard_parts(self, key, storage_id):
        self.calls.append("discard")
        if self.down:
            raise DependencyUnavailable("down")

    def delete(self, key):
        self.calls.append("delete")


class FakeMetadata:
    def get_by_key(self, object_key):
        return "the file"


def service(content, stored=b"12345678X"):
    calls = []
    upload = record(9, parts=(Part(1, 8, sha(content[:8])), Part(2, 1, sha(content[8:]))))
    store, objects = FakeStore(upload, calls), FakeObjects(stored, calls)
    built = UploadService(
        store, FakeMetadata(), None, objects, max_bytes=100, part_bytes=8, idle_seconds=60
    )
    return built, store, objects, calls


def test_a_file_is_published_only_after_its_bytes_were_read_back():
    uploads, store, _, calls = service(b"12345678X")
    assert uploads.complete(OWNER, store.upload.id) == "the file"
    assert calls == ["begin", "join", "read back", "finish"]
    assert store.finished == sha(b"12345678X")


def test_different_stored_bytes_are_never_published():
    uploads, store, _, calls = service(b"12345678X", stored=b"12345678Y")
    with pytest.raises(VerificationFailed):
        uploads.complete(OWNER, store.upload.id)
    assert calls == ["begin", "join", "read back", "failed"]


def test_cancel_closes_before_it_deletes():
    uploads, store, _, calls = service(b"12345678X")
    uploads.cancel(OWNER, store.upload.id)
    assert calls == ["cancelled", "discard", "delete", "cleared"]


def test_cancel_during_an_outage_leaves_the_cleanup_to_the_worker():
    uploads, store, objects, calls = service(b"12345678X")
    objects.down = True
    uploads.cancel(OWNER, store.upload.id)
    assert calls == ["cancelled", "discard"]
    assert store.upload.storage_cleared is False


def test_a_completing_upload_cannot_be_cancelled():
    uploads, store, _, calls = service(b"12345678X")
    store.upload = replace(store.upload, status="completing")
    with pytest.raises(UploadClosed):
        uploads.cancel(OWNER, store.upload.id)
    assert "discard" not in calls


def test_someone_elses_upload_cannot_be_touched():
    uploads, store, _, calls = service(b"12345678X")
    stranger, upload_id = uuid4(), store.upload.id
    for step in (uploads.get, uploads.cancel, uploads.complete):
        with pytest.raises(UploadNotFound):
            step(stranger, upload_id)
    with pytest.raises(UploadNotFound):
        uploads.expect_part(stranger, upload_id, 1)
    assert calls == []


class SlowRequest:
    """Delivers one byte at a time, with the same pause before each."""

    def __init__(self, size, pause):
        self.headers, self.size, self.pause = {"content-length": str(size)}, size, pause

    async def stream(self):
        for _ in range(self.size):
            await asyncio.sleep(self.pause)
            yield b"x"


def test_a_slow_sender_may_take_longer_than_the_silence_limit(monkeypatch):
    """Regression: a part had to arrive within 60 seconds, so 1 Mbps could never finish."""
    monkeypatch.setattr("app.upload_routes.SLOWEST_BYTES_PER_SECOND", 1)
    body = asyncio.run(receive(SlowRequest(size=20, pause=0.02), 20, silence_seconds=0.2))
    assert body == b"x" * 20


def test_a_trickle_of_bytes_cannot_hold_a_place_for_ever():
    with pytest.raises(ReceiveTimeout):
        asyncio.run(receive(SlowRequest(size=1000, pause=0.02), 1000, silence_seconds=0.2))
