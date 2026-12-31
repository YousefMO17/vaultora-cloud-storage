"""Rules of a large upload, against real PostgreSQL and RustFS."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from lab import PART, sha

DATA = os.urandom(PART * 2 + 1000)


@pytest.fixture
def upload(lab):
    return lab.start_upload("video.bin", DATA)


def test_parts_in_any_order_become_one_identical_file(lab, upload):
    assert upload["part_count"] == 3
    for number in (3, 1, 2):
        assert lab.put_part(upload, DATA, number).status_code == 200
        assert upload["id"] not in {file["id"] for file in lab.http.get("/api/files").json()}
        assert f"files/{upload['id']}" not in lab.object_keys()

    done = lab.complete(upload)
    assert done.status_code == 201
    assert done.json()["sha256"] == sha(DATA)
    assert lab.http.get(f"/api/files/{done.json()['id']}/content").content == DATA
    assert lab.key_of(done.json()["id"]) == f"files/{upload['id']}"
    state = lab.http.get(f"/api/uploads/{upload['id']}").json()
    assert (state["status"], state["bytes_received"]) == ("completed", len(DATA))
    events = [event["event"] for event in lab.events(done.headers["x-request-id"])]
    assert events == ["upload_completed", "request"]


def test_repeated_and_parallel_completion_create_one_file(lab, upload):
    for number in (1, 2, 3):
        lab.put_part(upload, DATA, number)
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: lab.complete(upload), range(4)))
    assert [answer.status_code for answer in answers] == [201] * 4
    assert len({answer.text for answer in answers}) == 1
    key = f"files/{upload['id']}"
    assert lab.sql(f"SELECT count(*) FROM versions WHERE object_key = '{key}'") == "1"


def test_damaged_part_is_refused_and_can_be_sent_again(lab, upload):
    refused = lab.put_part(upload, DATA, 1, claimed=sha(b"something else"))
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "part_damaged"
    assert lab.http.get(f"/api/uploads/{upload['id']}").json()["parts"] == []
    assert lab.put_part(upload, DATA, 1).status_code == 200


def test_sending_a_part_twice_is_harmless_but_counted(lab, upload):
    for number in (1, 2, 3, 3):
        assert lab.put_part(upload, DATA, number).status_code == 200
    assert lab.complete(upload).json()["sha256"] == sha(DATA)
    state = lab.http.get(f"/api/uploads/{upload['id']}").json()
    assert state["bytes_received"] == len(DATA) + 1000


def test_incomplete_upload_is_not_published(lab, upload):
    lab.put_part(upload, DATA, 1)
    answer = lab.complete(upload)
    assert answer.status_code == 409
    assert answer.json()["error"]["message"] == "2 part(s) have not arrived yet."
    assert lab.put_part(upload, DATA, 2).status_code == 200


def test_wrong_parts_are_refused_before_their_bytes_are_read(lab, upload):
    url = f"/api/uploads/{upload['id']}/parts"
    headers = {"X-Part-SHA256": sha(b"x")}
    assert lab.http.put(f"{url}/1", content=b"x", headers=headers).status_code == 400
    assert lab.http.put(f"{url}/0", content=b"x", headers=headers).status_code == 400
    assert lab.http.put(f"{url}/4", content=b"x", headers=headers).status_code == 400
    assert lab.http.put(f"{url}/1", content=b"x").status_code == 422
    assert lab.http.put(f"{url}/1", content=iter([b"x"]), headers=headers).status_code == 411


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"name": "zero.bin", "size_bytes": 0}, 400),
        ({"name": "", "size_bytes": 10}, 400),
        ({"name": "huge.bin", "size_bytes": 2**31 + 1}, 413),
        ({"name": "no-size.bin"}, 422),
    ],
)
def test_impossible_uploads_never_start(lab, body, status):
    before = lab.unfinished_storage()
    assert lab.http.post("/api/uploads", json=body).status_code == status
    assert lab.unfinished_storage() == before


def test_cancel_frees_the_space_and_closes_the_upload(lab, upload):
    lab.put_part(upload, DATA, 1)
    assert f"files/{upload['id']}" in lab.unfinished_storage()
    for _ in range(2):
        assert lab.http.delete(f"/api/uploads/{upload['id']}").status_code == 204
    assert f"files/{upload['id']}" not in lab.unfinished_storage()
    late = lab.put_part(upload, DATA, 2)
    assert (late.status_code, late.json()["error"]["code"]) == (409, "upload_closed")
    assert upload["id"] not in {item["id"] for item in lab.http.get("/api/uploads").json()}


def test_a_finished_file_cannot_be_cancelled(lab, upload):
    for number in (1, 2, 3):
        lab.put_part(upload, DATA, number)
    file_id = lab.complete(upload).json()["id"]
    assert lab.http.delete(f"/api/uploads/{upload['id']}").status_code == 409
    assert lab.http.get(f"/api/files/{file_id}/content").content == DATA


def test_unknown_upload(lab):
    answer = lab.http.get(f"/api/uploads/{uuid.uuid4()}")
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "upload_not_found")


def test_full_house_of_parts_stays_inside_the_memory_limit(lab):
    data = os.urandom(PART * 10)
    upload = lab.start_upload("ten-parts.bin", data)

    def send(number):
        while (answer := lab.put_part(upload, data, number)).status_code == 503:
            pass
        return answer.status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(send, range(1, 11))) == {200}
    assert lab.complete(upload).json()["sha256"] == sha(data)
    container = lab.compose("ps", "--quiet", "api").strip()
    assert lab.docker("inspect", "-f", "{{.State.OOMKilled}} {{.RestartCount}}", container) == (
        "false 0"
    )


@pytest.mark.parametrize("table", ["uploads", "upload_parts"])
def test_api_role_can_never_delete_upload_history(lab, table):
    assert lab.sql(f"SELECT has_table_privilege('vaultora_app', '{table}', 'DELETE')") == "f"
