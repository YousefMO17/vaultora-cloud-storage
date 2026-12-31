"""The folder tree: names, moves, loops and what deletion may not lose."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from lab import PART


def code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def names(lab, kind, **where):
    key = "name" if kind == "folders" else "original_name"
    return [item[key] for item in lab.http.get(f"/api/{kind}", params=where).json()]


def test_a_file_lives_in_exactly_one_folder(lab):
    school = lab.new_folder("School")
    maths = lab.new_folder("Maths", school["id"])
    stored = lab.upload("notes.txt", b"Hello Youssef", maths["id"]).json()
    assert stored["folder_id"] == maths["id"]
    assert names(lab, "files", folder_id=maths["id"]) == ["notes.txt"]
    assert names(lab, "files", folder_id=school["id"]) == []
    assert "notes.txt" not in names(lab, "files")
    path = lab.http.get(f"/api/folders/{maths['id']}/path").json()
    assert [folder["name"] for folder in path] == ["School", "Maths"]


def test_moving_and_renaming_never_touch_the_bytes(lab):
    target = lab.new_folder("Archive")
    stored = lab.upload("draft.txt", b"same bytes").json()
    objects = lab.object_keys()
    changed = lab.http.patch(
        f"/api/files/{stored['id']}", json={"name": "final.txt", "folder_id": target["id"]}
    ).json()
    assert changed == stored | {"original_name": "final.txt", "folder_id": target["id"]}
    assert lab.object_keys() == objects
    assert lab.http.get(f"/api/files/{stored['id']}/content").content == b"same bytes"

    back = lab.http.patch(f"/api/files/{stored['id']}", json={"folder_id": None}).json()
    assert back["folder_id"] is None
    assert back["original_name"] == "final.txt"


def test_a_name_is_unique_among_its_siblings_only(lab):
    first = lab.new_folder("Photos")
    assert code(lab.http.post("/api/folders", json={"name": "Photos"})) == (409, "name_taken")
    inner = lab.new_folder("Photos", first["id"])
    moved = lab.http.patch(f"/api/folders/{inner['id']}", json={"parent_id": None})
    assert code(moved) == (409, "name_taken")


def test_a_folder_cannot_enter_itself(lab):
    a = lab.new_folder("loop-a")
    b = lab.new_folder("loop-b", a["id"])
    for target in (a["id"], b["id"]):
        answer = lab.http.patch(f"/api/folders/{a['id']}", json={"parent_id": target})
        assert code(answer) == (409, "folder_loop")


def test_two_opposite_moves_at_once_cannot_build_a_loop(lab):
    """Each move alone is legal. Together they would cut both folders off from the top."""
    for number in range(8):
        a, b = lab.new_folder(f"x{number}"), lab.new_folder(f"y{number}")
        with ThreadPoolExecutor(2) as pool:
            jobs = [
                pool.submit(lab.http.patch, f"/api/folders/{one}", json={"parent_id": other})
                for one, other in ((a["id"], b["id"]), (b["id"], a["id"]))
            ]
        assert sorted(job.result().status_code for job in jobs) == [200, 409]


def test_many_requests_for_one_name_create_one_folder(lab):
    with ThreadPoolExecutor(6) as pool:
        jobs = [
            pool.submit(lab.http.post, "/api/folders", json={"name": "Only one"}) for _ in range(6)
        ]
    assert sorted(job.result().status_code for job in jobs) == [201, 409, 409, 409, 409, 409]


def test_only_an_empty_folder_can_be_deleted(lab):
    outer = lab.new_folder("Outer")
    inner = lab.new_folder("Inner", outer["id"])
    stored = lab.upload("kept.txt", b"kept", inner["id"]).json()
    for folder in (outer, inner):
        assert code(lab.http.delete(f"/api/folders/{folder['id']}")) == (409, "folder_not_empty")
    lab.http.patch(f"/api/files/{stored['id']}", json={"folder_id": None})
    assert lab.http.delete(f"/api/folders/{inner['id']}").status_code == 204
    assert lab.http.delete(f"/api/folders/{outer['id']}").status_code == 204
    assert code(lab.http.delete(f"/api/folders/{outer['id']}")) == (404, "folder_not_found")


def test_deleting_the_folder_of_an_unfinished_upload_keeps_the_upload(lab):
    folder = lab.new_folder("Short lived")
    content = os.urandom(PART + 10)
    upload = lab.start_upload("video.bin", content, folder["id"])
    lab.put_part(upload, content, 1)
    assert lab.http.delete(f"/api/folders/{folder['id']}").status_code == 204
    lab.put_part(upload, content, 2)
    stored = lab.complete(upload).json()
    assert stored["folder_id"] is None
    assert "video.bin" in names(lab, "files")


def test_a_large_upload_lands_in_its_folder(lab):
    folder = lab.new_folder("Videos")
    content = os.urandom(PART + 10)
    upload = lab.start_upload("video.bin", content, folder["id"])
    for number in (1, 2):
        lab.put_part(upload, content, number)
    assert lab.complete(upload).json()["folder_id"] == folder["id"]


def test_an_unknown_folder_stores_nothing(lab):
    objects, nowhere = lab.object_keys(), str(uuid4())
    refused = (404, "folder_not_found")
    assert code(lab.upload("lost.txt", b"x", nowhere)) == refused
    wanted = {"name": "lost.bin", "size_bytes": 1, "folder_id": nowhere}
    assert code(lab.http.post("/api/uploads", json=wanted)) == refused
    assert code(lab.http.post("/api/folders", json={"name": "a", "parent_id": nowhere})) == refused
    for kind, key in (("files", "folder_id"), ("folders", "parent_id")):
        assert code(lab.http.get(f"/api/{kind}", params={key: nowhere})) == refused
    stored = lab.upload("here.txt", b"x").json()
    moved = lab.http.patch(f"/api/files/{stored['id']}", json={"folder_id": nowhere})
    assert code(moved) == refused
    assert lab.object_keys() - objects == {lab.key_of(stored["id"])}


@pytest.mark.parametrize("body", [{}, {"name": None}, {"size_bytes": 1}, {"owner_id": "x"}])
def test_a_change_that_makes_no_sense_is_refused(lab, body):
    stored = lab.upload("fixed.txt", b"x").json()
    assert lab.http.patch(f"/api/files/{stored['id']}", json=body).status_code == 422


def test_a_bad_name_is_refused(lab):
    assert code(lab.http.post("/api/folders", json={"name": "a/b"})) == (400, "invalid_name")
