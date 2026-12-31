"""The change feed: complete, in order, and never ahead of a change that is still on its way."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from lab import PART

LOCAL = "00000000-0000-4000-8000-000000000001"


def read(lab, cursor=None, limit=200):
    params = {"limit": limit} | ({"cursor": cursor} if cursor else {})
    answer = lab.http.get("/api/changes", params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.fixture
def after(lab):
    """What has changed since the test began, as {id: item or None}."""
    start = read(lab, "now")["cursor"]

    def ask():
        items = read(lab, start)["items"]
        assert len({item["id"] for item in items}) == len(items)
        return {item["id"]: item["file"] or item["folder"] for item in items}

    return ask


def test_every_kind_of_change_is_reported(lab, after):
    folder = lab.new_folder("Reports")
    file = lab.upload("a.txt", b"one", folder["id"]).json()
    assert after() == {folder["id"]: folder, file["id"]: file}

    def latest():
        return after()[file["id"]]

    file = lab.upload("a.txt", b"two", folder["id"]).json()
    assert (latest()["version"], latest()["sha256"]) == (2, file["sha256"])
    lab.http.patch(f"/api/files/{file['id']}", json={"name": "b.txt", "folder_id": None})
    assert (latest()["original_name"], latest()["folder_id"]) == ("b.txt", None)
    lab.http.post(f"/api/files/{file['id']}/versions/1/restore")
    assert latest()["version"] == 3
    lab.http.delete(f"/api/files/{file['id']}")
    assert latest() is None
    lab.http.post(f"/api/trash/{file['id']}/restore")
    assert latest()["version"] == 3
    lab.http.patch(f"/api/folders/{folder['id']}", json={"name": "Old reports"})
    assert after()[folder["id"]]["name"] == "Old reports"
    lab.http.delete(f"/api/folders/{folder['id']}")
    assert after()[folder["id"]] is None

    content = os.urandom(PART + 1)
    upload = lab.start_upload("large.bin", content)
    for number in (1, 2):
        lab.put_part(upload, content, number)
    assert upload["id"] not in after()  # Not a file yet.
    stored = lab.complete(upload).json()
    assert after()[stored["id"]]["size_bytes"] == len(content)


def test_deleting_a_full_folder_reports_everything_inside(lab, after):
    top = lab.new_folder("Top")
    inner = lab.new_folder("Inner", top["id"])
    file = lab.upload("deep.txt", b"x", inner["id"]).json()
    lab.http.delete(f"/api/folders/{top['id']}", params={"with_contents": True})
    assert after() == {top["id"]: None, inner["id"]: None, file["id"]: None}

    # Coming back from the trash creates the folders again.
    lab.http.post(f"/api/trash/{file['id']}/restore")
    found = after()
    names = [item.get("name") or item["original_name"] for item in found.values() if item]
    assert sorted(names) == ["Inner", "Top", "deep.txt"]


def test_an_item_is_listed_once_however_often_it_changed(lab):
    start = read(lab, "now")["cursor"]
    first = lab.upload("busy.txt", b"0").json()
    second = lab.upload("calm.txt", b"0").json()
    for n in range(1, 6):
        lab.upload("busy.txt", bytes([n]))
    found = read(lab, start)["items"]
    assert [item["id"] for item in found] == [second["id"], first["id"]]
    assert found[1]["file"]["version"] == 6


def test_pages_and_repeats(lab):
    start = read(lab, "now")["cursor"]
    ids = [lab.upload(f"page {n}.txt", b"x").json()["id"] for n in range(5)]
    seen, cursor, more = [], start, True
    while more:
        page = read(lab, cursor, limit=2)
        assert read(lab, cursor, limit=2) == page  # An answer that got lost can be asked again.
        seen += [item["id"] for item in page["items"]]
        cursor, more = page["cursor"], page["more"]
    assert seen == ids
    assert read(lab, cursor)["items"] == []
    assert read(lab, cursor)["cursor"] == cursor


def test_without_a_cursor_the_feed_is_the_whole_vault(lab):
    items, cursor, more = [], None, True
    while more:
        page = read(lab, cursor)
        items, cursor, more = items + page["items"], page["cursor"], page["more"]
    files = {item["id"] for item in items if item["file"]}
    folders = {item["id"] for item in items if item["folder"]}
    assert files == set(lab.sql("SELECT id FROM files WHERE deleted_at IS NULL").split())
    assert folders == set(lab.sql("SELECT id FROM folders").split())


def test_a_reader_never_overtakes_a_change_that_is_not_committed(lab):
    """With a plain sequence, the later change would be visible first and the earlier one lost."""
    start = read(lab, "now")["cursor"]
    slow = lab.upload("slow.txt", b"1").json()
    start = read(lab, start)["cursor"]
    hold = (
        f"BEGIN; UPDATE files SET original_name = 'slowly.txt' WHERE id = '{slow['id']}';"
        " SELECT pg_sleep(4); COMMIT"
    )
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(lab.sql, hold)
        sleeping = "SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep'"
        lab.wait_for(lambda: lab.sql(sleeping) == "1")
        second = pool.submit(lab.upload, "fast.txt", b"2")
        early = read(lab, start)
        assert early["items"] == []  # The fast one waits behind the slow one.
        fast = second.result().json()
        first.result()
    assert [item["id"] for item in read(lab, early["cursor"])["items"]] == [slow["id"], fast["id"]]


def test_many_writers_lose_no_change(lab):
    cursor, seen = read(lab, "now")["cursor"], {}
    with ThreadPoolExecutor(5) as pool:
        jobs = [pool.submit(lab.upload, f"many {n % 6}.txt", os.urandom(9)) for n in range(30)]
        while True:
            finished = all(job.done() for job in jobs)
            page = read(lab, cursor, limit=3)
            cursor = page["cursor"]
            seen |= {item["id"]: item["file"]["version"] for item in page["items"]}
            if finished and not page["more"]:
                break
        assert {job.result().status_code for job in jobs} == {201}
    assert sorted(seen.values()) == [5] * 6
    for file_id, version in seen.items():
        assert lab.sql(f"SELECT current_version FROM files WHERE id = '{file_id}'") == str(version)


def test_each_owner_has_a_feed_of_their_own(lab):
    lab.upload("mine.txt", b"x")
    with lab.as_owner("guest") as guest:
        assert guest.get("/api/changes").json()["items"] == []
        mine = read(lab, "now")["cursor"]
        assert guest.get("/api/changes", params={"cursor": mine}).status_code == 410


@pytest.mark.parametrize("cursor", ["x", "WzFd", "WyJhIiwgIi0xIl0", "WyJhIiwgInRlbiJd"])
def test_an_invented_cursor_is_refused(lab, cursor):
    answer = lab.http.get("/api/changes", params={"cursor": cursor})
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_cursor")


def test_a_cursor_from_another_history_has_expired(lab):
    lab.upload("before.txt", b"x")
    known = read(lab, "now")["cursor"]
    lab.sql(f"UPDATE change_heads SET seq = seq - 1 WHERE owner_id = '{LOCAL}'")
    try:
        answer = lab.http.get("/api/changes", params={"cursor": known})
        assert (answer.status_code, answer.json()["error"]["code"]) == (410, "cursor_expired")
    finally:
        lab.sql(f"UPDATE change_heads SET seq = seq + 1 WHERE owner_id = '{LOCAL}'")
    read(lab, known)
    lab.sql(f"UPDATE change_heads SET epoch = gen_random_uuid() WHERE owner_id = '{LOCAL}'")
    assert lab.http.get("/api/changes", params={"cursor": known}).status_code == 410


def test_the_application_may_not_write_the_feed(lab):
    lab.sql("DELETE FROM changes", user="vaultora_app", check=False)
    assert lab.sql("SELECT count(*) > 0 FROM changes") == "t"


# Repeating a request


def send(lab, key, name="op.txt", content=b"once"):
    return lab.http.post(
        "/api/files", files={"file": (name, content)}, headers={"Idempotency-Key": str(key)}
    )


def test_a_repeated_upload_makes_one_version_and_one_object(lab):
    key = uuid4()
    first = send(lab, key)
    before = lab.object_keys()
    lab.upload("op.txt", b"somebody else was here in between")
    again = send(lab, key)
    assert (again.status_code, again.json()["version"]) == (201, 1)
    assert again.json()["sha256"] == first.json()["sha256"]
    assert len(lab.object_keys() - before) == 1  # Only the version in between.
    assert lab.http.get(f"/api/operations/{key}").json() == again.json()
    assert lab.http.get("/api/files").json()[0]["version"] == 2


def test_the_same_request_five_times_at_once_is_done_once(lab):
    key = uuid4()
    with ThreadPoolExecutor(5) as pool:
        answers = list(pool.map(lambda _: send(lab, key, "race.txt"), range(5)))
    assert [answer.json()["version"] for answer in answers] == [1] * 5
    assert lab.consistency()[0] == 0  # The four extra objects are gone.


def test_an_unknown_operation_and_a_foreign_one_look_the_same(lab):
    key = uuid4()
    send(lab, key, "own.txt")
    with lab.as_owner("guest") as guest:
        for wanted in (key, uuid4()):
            answer = guest.get(f"/api/operations/{wanted}")
            assert (answer.status_code, answer.json()["error"]["code"]) == (
                404,
                "operation_not_found",
            )
    assert lab.http.post(
        "/api/files", files={"file": ("n", b"x")}, headers={"Idempotency-Key": "not a uuid"}
    ).status_code == 422  # fmt: skip


def test_old_operations_are_forgotten_and_the_file_stays(lab):
    key = uuid4()
    file = send(lab, key, "kept.txt").json()
    lab.run_worker()
    assert lab.http.get(f"/api/operations/{key}").status_code == 200
    lab.sql(f"UPDATE operations SET created_at = now() - interval '31 days' WHERE id = '{key}'")
    assert '"operations_expired": 1' in lab.run_worker()
    assert lab.http.get(f"/api/operations/{key}").status_code == 404
    assert lab.http.get(f"/api/files/{file['id']}/content").content == b"once"


# The lock that keeps an owner's changes one after another


def test_a_file_cannot_enter_the_trash_while_the_tree_changes(lab):
    """The place written into the trash must be the place the file really had."""
    folder = lab.new_folder("Moving")
    file = lab.upload("inside.txt", b"x", folder["id"]).json()
    hold = (
        f"BEGIN; SELECT pg_advisory_xact_lock(hashtextextended('{LOCAL}', 0));"
        f" UPDATE folders SET name = 'Moved' WHERE id = '{folder['id']}';"
        " SELECT pg_sleep(3); COMMIT"
    )
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(lab.sql, hold)
        sleeping = "SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep'"
        lab.wait_for(lambda: lab.sql(sleeping) == "1")
        assert lab.http.delete(f"/api/files/{file['id']}").status_code == 204
        first.result()
    path = lab.sql(f"SELECT deleted_path FROM files WHERE id = '{file['id']}'")
    assert "Moved" in path, path
