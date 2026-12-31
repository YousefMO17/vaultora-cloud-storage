"""The journey and its input checks, against real PostgreSQL and RustFS."""

import hashlib
import json
import socket
import time
import uuid

import pytest


def test_notes_travels_through_every_layer(lab):
    notes = b"Hello Youssef"
    response = lab.upload("notes.txt", notes)
    assert response.status_code == 201
    stored = response.json()
    assert stored["size_bytes"] == 13
    assert stored["sha256"] == hashlib.sha256(notes).hexdigest()
    assert "object_key" not in stored

    row = lab.sql(f"SELECT original_name, current_version FROM files WHERE id = '{stored['id']}'")
    assert row == "notes.txt|1"
    assert lab.key_of(stored["id"]) in lab.object_keys()

    assert stored in lab.http.get("/api/files").json()
    download = lab.http.get(f"/api/files/{stored['id']}/content")
    assert download.content == notes
    assert download.headers["content-disposition"] == "attachment; filename*=UTF-8''notes.txt"

    events = [event["event"] for event in lab.events(response.headers["x-request-id"])]
    assert events == ["object_stored", "metadata_committed", "request"]


@pytest.mark.parametrize(
    ("name", "content"),
    [("empty.bin", b""), ("every-byte.bin", bytes(range(256)) * 300), ("ملاحظات.txt", b"\xd9\x8a")],
)
def test_bytes_and_names_survive_unchanged(lab, name, content):
    stored = lab.upload(name, content).json()
    assert stored["original_name"] == name
    assert lab.http.get(f"/api/files/{stored['id']}/content").content == content


def test_same_upload_twice_creates_two_versions(lab):
    """Documents a known gap: a retried upload is not recognised as a repeat."""
    first, second = (lab.upload("retry.txt", b"same").json() for _ in range(2))
    assert first["sha256"] == second["sha256"]
    assert (first["id"], first["version"] + 1) == (second["id"], second["version"])


def test_oversized_upload_is_refused_and_leaves_nothing_behind(lab):
    rows, objects = lab.sql("SELECT count(*) FROM files"), lab.object_keys()
    slightly_over = lab.upload("big.bin", b"x" * (1048576 + 1))
    far_over = lab.upload("huge.bin", b"x" * (1048576 * 2))
    for response in (slightly_over, far_over):
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "upload_too_large"
    assert lab.sql("SELECT count(*) FROM files") == rows
    assert lab.object_keys() == objects


def test_extra_parallel_uploads_are_asked_to_wait(lab):
    """Regression: a full /tmp was once reported as a mistake in the client's request."""
    head = (
        "POST /api/files HTTP/1.1\r\nHost: lab\r\nContent-Length: 1000\r\n"
        "Content-Type: multipart/form-data; boundary=x\r\n\r\n--x\r\n"
    )
    unfinished = [socket.create_connection(("127.0.0.1", lab.port)) for _ in range(5)]
    try:
        for connection in unfinished:
            connection.sendall(head.encode())
        time.sleep(1)
        busy = lab.upload("sixth.txt", b"x")
        assert busy.status_code == 503
        assert busy.json()["error"]["code"] == "server_busy"
        assert lab.http.get("/api/files").status_code == 200
    finally:
        for connection in unfinished:
            connection.close()
    time.sleep(1)
    assert lab.upload("sixth.txt", b"x").status_code == 201


def test_upload_without_a_length_is_refused(lab):
    response = lab.http.post("/api/files", content=iter([b"unknown length"]))
    assert response.status_code == 411


def test_upload_without_a_file_is_refused(lab):
    assert lab.http.post("/api/files", data={"other": "field"}).status_code == 422


def test_unknown_and_malformed_ids(lab):
    unknown = lab.http.get(f"/api/files/{uuid.uuid4()}/content")
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "file_not_found"
    assert unknown.json()["error"]["request_id"] == unknown.headers["x-request-id"]
    assert lab.http.get("/api/files/not-an-id/content").status_code == 422


def test_only_the_api_is_published_and_only_on_loopback(lab):
    published = []
    for line in lab.compose("ps", "--format", "json").splitlines():
        for port in json.loads(line)["Publishers"]:
            if port["PublishedPort"]:
                published.append((port["URL"], port["PublishedPort"], port["TargetPort"]))
    assert published == [("127.0.0.1", lab.port, 8000)]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE versions SET size_bytes = 0",
        "UPDATE files SET owner_id = '00000000-0000-4000-8000-000000000002'",
        "DROP TABLE versions CASCADE",
    ],
)
def test_api_database_role_cannot_rewrite_files_or_history(lab, statement):
    lab.upload("fixed.txt", b"fixed")
    look = "SELECT id, owner_id, number, size_bytes FROM files JOIN versions ON file_id = id"
    before = lab.sql(look)
    assert before
    lab.sql(statement, user="vaultora_app", check=False)
    assert lab.sql(look) == before
