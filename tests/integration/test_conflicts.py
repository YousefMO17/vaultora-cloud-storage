"""Two edits of one version: both are kept, and only an explicit decision ends the conflict."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from lab import PART

ID = "11111111-1111-4111-8111-111111111111"


def put(lab, name, content, base=None, device="", **query):
    query |= {"base": base} if base else {}
    answer = lab.http.post(
        "/api/files", files={"file": (name, content)}, params=query | {"device": device}
    )
    assert answer.status_code == 201, answer.text
    return answer.json()


def base_of(file):
    return f"{file['id']}:{file['version']}"


def content_of(lab, file):
    return lab.http.get(f"/api/files/{file['id']}/content").content


def current(lab, file):
    found = [f for f in lab.http.get("/api/files", params={"limit": 200}).json()]
    return next((f for f in found if f["id"] == file["id"]), None)


def open_conflict(lab, copy):
    return next((c for c in lab.http.get("/api/conflicts").json() if c["id"] == copy["id"]), None)


def decide(lab, conflict, keep, **seen):
    seen = {
        "original_version": conflict["original"]["version"],
        "other_version": conflict["other"]["version"],
    } | seen
    return lab.http.post(f"/api/conflicts/{conflict['id']}/resolve", json={"keep": keep} | seen)


@pytest.fixture
def two(lab):
    """A file at version 2, and a second edit of version 1 that came too late."""
    name = f"{uuid4().hex[:8]}.txt"
    first = put(lab, name, b"base", "new")
    second = put(lab, name, b"from the desktop", base_of(first), "desktop")
    late = put(lab, name, b"from the laptop", base_of(first), "laptop")
    return second, late, open_conflict(lab, late)


# When an upload is a conflict, and when it is not


def test_an_edit_of_the_current_version_is_the_next_version(lab):
    first = put(lab, "calm.txt", b"one", "new")
    second = put(lab, "calm.txt", b"two", base_of(first))
    assert (second["id"], second["version"], second["conflict_of"]) == (first["id"], 2, None)


def test_a_late_edit_is_kept_next_to_the_original(lab, two):
    second, late, conflict = two
    assert late["conflict_of"] == second["id"]
    assert late["original_name"] == second["original_name"].replace(
        ".txt", " (conflict from laptop).txt"
    )
    assert current(lab, second)["version"] == 2
    assert content_of(lab, second) == b"from the desktop"
    assert content_of(lab, late) == b"from the laptop"
    assert (conflict["base_version"], conflict["device"]) == (1, "laptop")
    assert conflict["original"] == current(lab, second)
    assert conflict["other"] == current(lab, late)


def test_two_new_files_with_one_name(lab):
    first = put(lab, "both-new.txt", b"A", "new", "laptop")
    late = put(lab, "both-new.txt", b"B", "new", "desktop")
    assert late["conflict_of"] == first["id"]
    assert open_conflict(lab, late)["base_version"] is None


def test_the_same_content_twice_is_no_conflict(lab):
    first = put(lab, "agreed.txt", b"base", "new")
    put(lab, "agreed.txt", b"same words", base_of(first))
    late = put(lab, "agreed.txt", b"same words", base_of(first))
    assert (late["id"], late["conflict_of"]) == (first["id"], None)


def test_an_edit_follows_a_file_that_was_renamed(lab):
    first = put(lab, "old-name.txt", b"base", "new")
    lab.http.patch(f"/api/files/{first['id']}", json={"name": "new-name.txt"})
    second = put(lab, "old-name.txt", b"edited", base_of(first))
    assert (second["id"], second["original_name"]) == (first["id"], "new-name.txt")


def test_an_edit_of_a_deleted_file_is_a_new_file(lab):
    first = put(lab, "gone.txt", b"base", "new")
    lab.http.delete(f"/api/files/{first['id']}")
    second = put(lab, "gone.txt", b"still needed", base_of(first))
    assert second["id"] != first["id"]
    assert (second["original_name"], second["version"]) == ("gone.txt", 1)
    assert second["conflict_of"] is None


def test_another_file_with_the_same_name_and_number_is_not_the_base(lab):
    """The number alone would match. That is why a base also names the file."""
    first = put(lab, "twin.txt", b"base", "new")
    lab.http.delete(f"/api/files/{first['id']}")
    other = put(lab, "twin.txt", b"a different file", "new")
    assert other["version"] == first["version"]
    late = put(lab, "twin.txt", b"edit of the first", base_of(first))
    assert late["conflict_of"] == other["id"]


def test_without_a_base_everything_is_as_before(lab):
    """Clients of earlier milestones do not say what they have seen."""
    put(lab, "plain.txt", b"one")
    again = put(lab, "plain.txt", b"two")
    assert (again["version"], again["conflict_of"]) == (2, None)


@pytest.mark.parametrize("base", ["", "old", "new:1", "123:4", ID, f"{ID}:0"])
def test_an_invented_base_is_refused(lab, base):
    answer = lab.http.post("/api/files?base=" + base, files={"file": ("x.txt", b"x")})
    assert answer.status_code == 422


def test_names_of_copies_stay_free_and_harmless(lab):
    first = put(lab, "many.txt", b"base", "new")
    put(lab, "many.txt", b"winner", base_of(first))
    names = [
        put(lab, "many.txt", b"%d" % n, base_of(first), device)["original_name"]
        for n, device in enumerate(["laptop", "laptop", "", "../../etc: <b>"])
    ]
    assert names == [
        "many (conflict from laptop).txt",
        "many (conflict from laptop 2).txt",
        "many (conflict).txt",
        "many (conflict from etc b).txt",
    ]


def test_of_many_late_edits_none_is_lost(lab):
    """Eight devices edit the same version, four at a time. One wins, seven wait."""
    first = put(lab, "race.txt", b"base", "new")
    with ThreadPoolExecutor(4) as pool:
        done = list(
            pool.map(lambda n: put(lab, "race.txt", b"%d" % n, base_of(first), f"d{n}"), range(8))
        )
    assert sorted(file["conflict_of"] is None for file in done) == [False] * 7 + [True]
    assert sorted(content_of(lab, file) for file in done) == [b"%d" % n for n in range(8)]


def test_a_repeated_request_makes_one_copy(lab):
    first = put(lab, "again.txt", b"base", "new")
    put(lab, "again.txt", b"winner", base_of(first))
    key = {"Idempotency-Key": str(uuid4())}
    answers = [
        lab.http.post(
            "/api/files",
            files={"file": ("again.txt", b"late")},
            params={"base": base_of(first)},
            headers=key,
        ).json()
        for _ in range(3)
    ]
    assert len({answer["id"] for answer in answers}) == 1
    assert answers[2]["conflict_of"] == first["id"]
    assert lab.http.get(f"/api/operations/{key['Idempotency-Key']}").json() == answers[0]


def test_a_large_upload_is_compared_when_it_is_complete(lab):
    """It starts from the current version. While its parts travel, somebody else is faster."""
    first = put(lab, "film.bin", b"base", "new")
    content = os.urandom(PART + 10)
    wanted = {"name": "film.bin", "size_bytes": len(content), "base": base_of(first)}
    upload = lab.http.post("/api/uploads", json=wanted | {"device": "laptop"}).json()
    lab.put_part(upload, content, 1)
    lab.put_part(upload, content, 2)
    put(lab, "film.bin", b"faster", base_of(first))
    done = lab.http.post(f"/api/uploads/{upload['id']}/complete").json()
    assert done["conflict_of"] == first["id"]
    assert done["original_name"] == "film (conflict from laptop).bin"
    assert content_of(lab, first) == b"faster"
    assert content_of(lab, done) == content
    # Completing again, after a lost answer, names the same file.
    assert lab.http.post(f"/api/uploads/{upload['id']}/complete").json() == done


# Decisions


def test_keeping_the_original(lab, two):
    second, late, conflict = two
    answer = decide(lab, conflict, "original")
    assert (answer.status_code, answer.json()["version"]) == (200, 2)
    assert open_conflict(lab, late) is None
    assert current(lab, late) is None
    trash = {file["id"] for file in lab.http.get("/api/trash", params={"limit": 200}).json()}
    assert late["id"] in trash  # Not kept, but not thrown away either.


def test_keeping_the_other_one(lab, two):
    second, late, conflict = two
    record = decide(lab, conflict, "other").json()
    assert (record["id"], record["version"]) == (second["id"], 3)
    assert content_of(lab, second) == b"from the laptop"
    old = lab.http.get(f"/api/files/{second['id']}/content", params={"version": 2})
    assert old.content == b"from the desktop"
    assert current(lab, late) is None
    assert open_conflict(lab, late) is None


def test_keeping_both(lab, two):
    second, late, conflict = two
    cursor = lab.http.get("/api/changes", params={"cursor": "now"}).json()["cursor"]
    assert decide(lab, conflict, "both").status_code == 200
    assert open_conflict(lab, late) is None
    assert current(lab, second)["version"] == 2
    assert current(lab, late) == late | {"conflict_of": None}
    # Other pages must hear that there is nothing to decide any more.
    news = lab.http.get("/api/changes", params={"cursor": cursor}).json()["items"]
    assert [item["id"] for item in news] == [late["id"]]


@pytest.mark.parametrize("keep", ["original", "other", "both"])
def test_a_decision_about_an_older_version_is_refused(lab, two, keep):
    """Otherwise the decision itself would silently overwrite an edit that nobody has seen."""
    second, late, conflict = two
    put(lab, second["original_name"], b"a third edit", base_of(second))
    answer = decide(lab, conflict, keep)
    assert (answer.status_code, answer.json()["error"]["code"]) == (409, "version_changed")
    assert current(lab, second)["version"] == 3
    assert current(lab, late) is not None
    assert decide(lab, open_conflict(lab, late), keep).status_code == 200


def test_a_conflict_is_decided_once(lab, two):
    conflict = two[2]
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda keep: decide(lab, conflict, keep), ["other", "original"]))
    assert sorted(answer.status_code for answer in answers) == [200, 404]
    assert {answer.json().get("error", {}).get("code") for answer in answers} == {
        None, "conflict_not_found",
    }  # fmt: skip


def test_deleting_the_copy_by_hand_decides_as_well(lab, two):
    second, late, _ = two
    lab.http.delete(f"/api/files/{late['id']}")
    assert open_conflict(lab, late) is None
    lab.http.post(f"/api/trash/{late['id']}/restore", json={})
    assert open_conflict(lab, late) is not None  # Taken back, so the question is open again.


def test_deleting_the_original_leaves_an_ordinary_file(lab, two):
    second, late, _ = two
    lab.http.delete(f"/api/files/{second['id']}")
    assert open_conflict(lab, late) is None
    assert current(lab, late)["conflict_of"] is None


def test_a_conflict_about_a_copy_moves_up_when_the_copy_leaves(lab, two):
    second, late, conflict = two
    put(lab, late["original_name"], b"laptop, improved", base_of(late))
    deeper = put(lab, late["original_name"], b"seen on the phone", base_of(late), "phone")
    assert deeper["conflict_of"] == late["id"]
    assert decide(lab, open_conflict(lab, late), "original").status_code == 200
    assert open_conflict(lab, deeper)["original"]["id"] == second["id"]


def test_conflicts_belong_to_their_owner(lab, two):
    conflict = two[2]
    with lab.as_owner("guest") as guest:
        assert guest.get("/api/conflicts").json() == []
        seen = {"original_version": 2, "other_version": 1}
        answer = guest.post(
            f"/api/conflicts/{conflict['id']}/resolve", json={"keep": "both"} | seen
        )
        assert answer.status_code == 404
        # A base that names somebody else's file does not reach that file.
        made = guest.post(
            "/api/files",
            files={"file": ("mine.txt", b"x")},
            params={"base": base_of(conflict["original"])},
        ).json()
    assert (made["version"], made["original_name"]) == (1, "mine.txt")
    assert current(lab, two[0])["version"] == 2


# Deleting, storage and the end of the trash


def test_a_deletion_of_an_older_version_is_refused(lab):
    first = put(lab, "busy.txt", b"one", "new")
    put(lab, "busy.txt", b"two", base_of(first))
    answer = lab.http.delete(f"/api/files/{first['id']}", params={"version": 1})
    assert (answer.status_code, answer.json()["error"]["code"]) == (409, "version_changed")
    assert lab.http.delete(f"/api/files/{first['id']}", params={"version": 2}).status_code == 204


def test_bytes_that_two_files_share_stay_until_both_are_gone(lab, two):
    second, late, conflict = two
    decide(lab, conflict, "other")
    key = lab.key_of(second["id"])
    assert lab.http.delete(f"/api/trash/{late['id']}").status_code == 204
    lab.run_worker()
    assert key in lab.object_keys()
    assert content_of(lab, second) == b"from the laptop"
    assert lab.sql(f"SELECT count(*) FROM conflicts WHERE copy_id = '{late['id']}'") == "0"
    assert lab.consistency()[0] == 0


def test_a_file_in_conflict_can_be_deleted_for_good(lab, two):
    second, late, _ = two
    for file in (second, late):
        lab.http.delete(f"/api/files/{file['id']}")
        assert lab.http.delete(f"/api/trash/{file['id']}").status_code == 204
    assert lab.sql(f"SELECT count(*) FROM conflicts WHERE file_id = '{second['id']}'") == "0"
