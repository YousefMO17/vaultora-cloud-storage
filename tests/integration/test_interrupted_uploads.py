"""Interruptions: lost connections, crashes, outages and uploads nobody finishes."""

import json
import os
import socket
import time

import pytest
from lab import PART, sha

DATA = os.urandom(PART * 2 + 1000)


@pytest.fixture
def upload(lab):
    return lab.start_upload("video.bin", DATA)


def open_part(lab, upload, number, first_bytes):
    """Start sending a part by hand, so the test decides when it stops."""
    connection = socket.create_connection(("127.0.0.1", lab.port))
    connection.sendall(
        f"PUT /api/uploads/{upload['id']}/parts/{number} HTTP/1.1\r\nHost: lab\r\n"
        f"Content-Length: {PART}\r\nX-Part-SHA256: {'0' * 64}\r\n\r\n".encode()
        + first_bytes
    )
    return connection


def change_row(lab, upload, sql_change):
    lab.sql(f"UPDATE uploads SET {sql_change} WHERE id = '{upload['id']}'")


def status(lab, upload):
    return lab.http.get(f"/api/uploads/{upload['id']}").json()["status"]


def test_resume_after_the_api_is_killed_sends_only_the_missing_part(lab, upload):
    lab.put_part(upload, DATA, 1)
    lab.put_part(upload, DATA, 3)
    lab.compose("kill", "api")
    lab.compose("start", "api")
    lab.wait_until_ready()

    state = lab.http.get(f"/api/uploads/{upload['id']}").json()
    assert [part["number"] for part in state["parts"]] == [1, 3]
    lab.put_part(upload, DATA, 2)
    assert lab.complete(upload).json()["sha256"] == sha(DATA)
    state = lab.http.get(f"/api/uploads/{upload['id']}").json()
    assert state["bytes_received"] == len(DATA)


def test_half_a_part_is_never_recorded_and_frees_its_place(lab, upload):
    for _ in range(6):  # One more than the number of places.
        open_part(lab, upload, 1, b"x" * 1000).close()
    time.sleep(1)
    assert lab.http.get(f"/api/uploads/{upload['id']}").json()["parts"] == []
    assert lab.put_part(upload, DATA, 1).status_code == 200
    # Regression: a closed connection was logged as a server error with a traceback.
    log = lab.compose("logs", "api", "--no-log-prefix")
    assert '"status": 499' in log
    assert "unhandled_error" not in log


def test_a_silent_sender_loses_its_place(lab, upload):
    with open_part(lab, upload, 1, b"x") as connection:
        connection.settimeout(10)
        answer = ""
        while "}}" not in answer:  # The headers and the JSON body may arrive apart.
            answer += connection.recv(65536).decode()
    assert answer.startswith("HTTP/1.1 408")
    assert "receive_timeout" in answer


def test_store_outage_pauses_an_upload_without_losing_parts(lab, upload):
    unwanted = lab.start_upload("unwanted.bin", DATA)
    lab.put_part(upload, DATA, 1)
    lab.compose("stop", "objects")
    try:
        assert lab.put_part(upload, DATA, 2).status_code == 503
        assert lab.http.delete(f"/api/uploads/{unwanted['id']}").status_code == 204
        assert '"cleanup_failed"' in lab.run_worker(check=False)
    finally:
        lab.compose("start", "objects")
    lab.wait_until_ready()
    # The postponed cleanup of the cancelled upload happens now.
    assert f"files/{unwanted['id']}" in lab.unfinished_storage()
    lab.run_worker()
    assert f"files/{unwanted['id']}" not in lab.unfinished_storage()

    lab.put_part(upload, DATA, 2)
    lab.put_part(upload, DATA, 3)
    assert lab.complete(upload).json()["sha256"] == sha(DATA)


def test_worker_finishes_a_completion_whose_process_died(lab, upload):
    for number in (1, 2, 3):
        lab.put_part(upload, DATA, number)
    change_row(lab, upload, "status = 'completing', updated_at = now() - interval '10 minutes'")
    assert lab.put_part(upload, DATA, 1).status_code == 409
    assert '"recovered": 1' in lab.run_worker()
    file_id = lab.complete(upload).json()["id"]  # Asking again only returns the result.
    assert lab.http.get(f"/api/files/{file_id}/content").content == DATA


def test_lost_parts_end_as_a_failed_upload_not_as_a_broken_file(lab, upload):
    for number in (1, 2, 3):
        lab.put_part(upload, DATA, number)
    lab.discard_storage(upload["id"])
    answer = lab.complete(upload)
    assert (answer.status_code, answer.json()["error"]["code"]) == (500, "verification_failed")
    assert status(lab, upload) == "failed"
    key = f"files/{upload['id']}"
    assert lab.sql(f"SELECT count(*) FROM versions WHERE object_key = '{key}'") == "0"


def test_idle_uploads_expire_and_fresh_ones_survive(lab, upload):
    fresh = lab.start_upload("fresh.bin", DATA)
    lab.put_part(upload, DATA, 1)
    change_row(lab, upload, "updated_at = now() - interval '2 days'")
    lab.run_worker()
    assert (status(lab, upload), status(lab, fresh)) == ("expired", "open")
    stored = lab.unfinished_storage()
    assert f"files/{upload['id']}" not in stored
    assert f"files/{fresh['id']}" in stored


def test_storage_without_any_row_is_found_and_removed(lab, upload):
    lab.create_unknown_storage("files/no-row")
    lab.run_worker()
    assert "files/no-row" in lab.unfinished_storage(), "too young to be sure"
    time.sleep(2)
    lab.run_worker(idle_seconds=1)
    assert "files/no-row" not in lab.unfinished_storage()


def test_worker_reports_its_health(lab):
    state = json.loads(lab.compose("ps", "--format", "json", "worker"))
    assert state["Health"] == "healthy"


def test_worker_stops_when_asked_instead_of_being_killed(lab):
    """Regression: every stop used up the grace period and ended with exit code 137."""
    container = lab.compose("ps", "--quiet", "worker").strip()
    lab.compose("stop", "worker")
    try:
        assert lab.docker("inspect", "-f", "{{.State.ExitCode}}", container) == "0"
    finally:
        lab.compose("start", "worker")
