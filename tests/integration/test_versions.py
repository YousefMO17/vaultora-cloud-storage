"""The same name again: a new version, never a lost one."""

from concurrent.futures import ThreadPoolExecutor

from lab import PART, sha


def code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def content(lab, file_id, version=None):
    params = {"version": version} if version else {}
    return lab.http.get(f"/api/files/{file_id}/content", params=params).content


def versions(lab, file_id):
    return lab.http.get(f"/api/files/{file_id}/versions").json()


def restore(lab, file_id, number):
    return lab.http.post(f"/api/files/{file_id}/versions/{number}/restore")


def test_the_same_name_becomes_the_next_version(lab):
    first = lab.upload("report.txt", b"draft").json()
    second = lab.upload("report.txt", b"final").json()
    assert (first["id"], first["created_at"]) == (second["id"], second["created_at"])
    assert (first["version"], second["version"]) == (1, 2)
    names = [file["original_name"] for file in lab.http.get("/api/files").json()]
    assert names.count("report.txt") == 1

    assert content(lab, first["id"]) == b"final"
    assert content(lab, first["id"], 1) == b"draft"
    newest, oldest = versions(lab, first["id"])
    assert (newest["number"], newest["replaced_at"]) == (2, None)
    assert (oldest["number"], oldest["sha256"]) == (1, sha(b"draft"))
    assert oldest["replaced_at"] == newest["created_at"]


def test_another_folder_or_a_case_change_is_another_file(lab):
    folder = lab.new_folder("elsewhere")
    here = lab.upload("same.txt", b"1").json()
    there = lab.upload("same.txt", b"2", folder["id"]).json()
    upper = lab.upload("Same.txt", b"3").json()
    assert len({here["id"], there["id"], upper["id"]}) == 3
    assert {here["version"], there["version"], upper["version"]} == {1}


def test_restoring_adds_a_version_and_copies_no_bytes(lab):
    file_id = lab.upload("plan.txt", b"good plan").json()["id"]
    lab.upload("plan.txt", b"bad idea")
    objects = lab.object_keys()

    restored = restore(lab, file_id, 1).json()
    assert (restored["version"], restored["sha256"]) == (3, sha(b"good plan"))
    assert content(lab, file_id) == b"good plan"
    assert content(lab, file_id, 2) == b"bad idea"  # The mistake stays visible too.
    assert [v["restored_from"] for v in versions(lab, file_id)] == [1, None, None]
    assert lab.object_keys() == objects
    assert lab.key_of(file_id, 3) == lab.key_of(file_id, 1)


def test_a_restore_that_makes_no_sense_is_refused(lab):
    file_id = lab.upload("steady.txt", b"x").json()["id"]
    assert code(restore(lab, file_id, 1)) == (409, "already_current")
    assert code(restore(lab, file_id, 9)) == (404, "version_not_found")
    assert code(restore(lab, "0" * 8 + "-0000-4000-8000-" + "0" * 12, 1)) == (404, "file_not_found")
    assert restore(lab, file_id, 0).status_code == 422
    assert restore(lab, file_id, 2**31).status_code == 422
    assert len(versions(lab, file_id)) == 1


def test_versions_belong_to_their_owner(lab):
    file_id = lab.upload("private.txt", b"mine").json()["id"]
    lab.upload("private.txt", b"mine 2")
    with lab.as_owner("guest") as guest:
        path = f"/api/files/{file_id}"
        assert code(guest.get(f"{path}/versions")) == (404, "file_not_found")
        assert code(guest.post(f"{path}/versions/1/restore")) == (404, "file_not_found")
        assert guest.get(f"{path}/content", params={"version": 1}).status_code == 404


def test_many_uploads_of_one_name_at_once_all_enter_the_history(lab):
    bodies = [f"writer {n}".encode() for n in range(5)]
    with ThreadPoolExecutor(len(bodies)) as pool:
        answers = list(pool.map(lambda body: lab.upload("busy.txt", body), bodies))
    assert {answer.status_code for answer in answers} == {201}
    files = [answer.json() for answer in answers]
    assert len({file["id"] for file in files}) == 1
    assert sorted(file["version"] for file in files) == [1, 2, 3, 4, 5]
    file_id = files[0]["id"]
    assert {content(lab, file_id, n) for n in range(1, 6)} == set(bodies)
    assert [v["number"] for v in versions(lab, file_id) if v["replaced_at"] is None] == [5]


def test_two_restores_at_once_leave_one_line_of_history(lab):
    file_id = lab.upload("twice.txt", b"one").json()["id"]
    lab.upload("twice.txt", b"two")
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: restore(lab, file_id, 1), range(2)))
    assert sorted(answer.json()["version"] for answer in answers) == [3, 4]


def test_a_large_upload_also_becomes_a_version(lab):
    small = lab.upload("video.bin", b"placeholder").json()
    body = b"v" * (PART + 5)
    upload = lab.start_upload("video.bin", body)
    for number in (1, 2):
        lab.put_part(upload, body, number)
    done = lab.complete(upload)
    assert (done.json()["id"], done.json()["version"]) == (small["id"], 2)
    # A lost answer makes the client ask again. That is not another version.
    assert lab.complete(upload).json() == done.json()
    lab.upload("video.bin", b"newer")
    assert lab.complete(upload).json()["version"] == 2


def test_renaming_onto_an_existing_name_is_refused(lab):
    lab.upload("taken.txt", b"a")
    other = lab.upload("other.txt", b"b").json()
    answer = lab.http.patch(f"/api/files/{other['id']}", json={"name": "taken.txt"})
    assert code(answer) == (409, "name_taken")


def test_a_long_history_is_read_page_by_page(lab):
    for n in range(7):
        file_id = lab.upload("log.txt", str(n).encode()).json()["id"]
    seen, cursor = [], None
    while True:
        params = {"limit": 3} | ({"cursor": cursor} if cursor else {})
        answer = lab.http.get(f"/api/files/{file_id}/versions", params=params)
        seen += [version["number"] for version in answer.json()]
        if not (cursor := answer.headers.get("X-Next-Cursor")):
            break
    assert seen == [7, 6, 5, 4, 3, 2, 1]
    bad = lab.http.get(f"/api/files/{file_id}/versions", params={"cursor": "WyJhYmMiXQ"})
    assert code(bad) == (400, "invalid_cursor")


def test_the_history_cannot_be_rewritten_by_the_application(lab):
    lab.upload("fixed.txt", b"a")
    for change in ("sha256 = repeat('b', 64)", "object_key = 'x'", "number = 9"):
        lab.sql(f"UPDATE versions SET {change}", user="vaultora_app", check=False)
    assert lab.sql("SELECT count(*) FROM versions WHERE object_key = 'x' OR number = 9") == "0"
    assert lab.consistency("--older-than", "0", "--read")[0] == 0
