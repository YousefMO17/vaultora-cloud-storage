"""Deleting is reversible until retention ends."""

import pytest


def code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def trash(lab):
    return {file["original_name"]: file for file in lab.http.get("/api/trash").json()}


def delete(lab, file_id):
    answer = lab.http.delete(f"/api/files/{file_id}")
    assert answer.status_code == 204, answer.text


def restore(lab, file_id, **body):
    return lab.http.post(f"/api/trash/{file_id}/restore", json=body or None)


def listed(lab, folder_id=None):
    params = {"folder_id": folder_id} if folder_id else {}
    return [file["original_name"] for file in lab.http.get("/api/files", params=params).json()]


def path(lab, folder_id):
    return [f["name"] for f in lab.http.get(f"/api/folders/{folder_id}/path").json()]


def test_a_deleted_file_comes_back_with_its_whole_history(lab):
    folder = lab.new_folder("Letters")
    file_id = lab.upload("letter.txt", b"one", folder["id"]).json()["id"]
    before = lab.upload("letter.txt", b"two", folder["id"]).json()
    delete(lab, file_id)

    assert listed(lab, folder["id"]) == []
    for request in (
        lab.http.get(f"/api/files/{file_id}/content"),
        lab.http.get(f"/api/files/{file_id}/versions"),
        lab.http.patch(f"/api/files/{file_id}", json={"name": "x"}),
        lab.http.delete(f"/api/files/{file_id}"),
    ):
        assert code(request) == (404, "file_not_found")
    assert trash(lab)["letter.txt"]["path"] == ["Letters"]

    assert restore(lab, file_id).json() == before
    assert len(lab.http.get(f"/api/files/{file_id}/versions").json()) == 2
    assert "letter.txt" not in trash(lab)
    assert code(restore(lab, file_id)) == (404, "file_not_found")


def test_a_deleted_name_is_free_and_the_way_back_asks_for_another(lab):
    old = lab.upload("todo.txt", b"old").json()
    delete(lab, old["id"])
    new = lab.upload("todo.txt", b"new").json()
    assert (new["id"] != old["id"], new["version"]) == (True, 1)

    assert code(restore(lab, old["id"])) == (409, "name_taken")
    assert "todo.txt" in trash(lab)
    assert restore(lab, old["id"], name="todo (old).txt").json()["id"] == old["id"]
    assert lab.http.get(f"/api/files/{new['id']}/content").content == b"new"


def test_the_way_back_follows_a_folder_that_has_moved(lab):
    folder, other = lab.new_folder("Trip"), lab.new_folder("Years")
    stored = lab.upload("ticket.txt", b"t", folder["id"]).json()
    delete(lab, stored["id"])
    lab.http.patch(f"/api/folders/{folder['id']}", json={"name": "Rome", "parent_id": other["id"]})
    back = restore(lab, stored["id"]).json()
    assert path(lab, back["folder_id"]) == ["Years", "Rome"]


def test_a_whole_folder_goes_and_its_files_find_the_way_back(lab):
    work = lab.new_folder("Work")
    year = lab.new_folder("2026", work["id"])
    lab.new_folder("Empty", work["id"])
    top = lab.upload("a.txt", b"a", work["id"]).json()
    deep = lab.upload("b.txt", b"b", year["id"]).json()
    earlier = lab.upload("c.txt", b"c", year["id"]).json()
    delete(lab, earlier["id"])

    url = f"/api/folders/{work['id']}"
    assert code(lab.http.delete(url)) == (409, "folder_not_empty")
    assert lab.http.delete(url, params={"with_contents": True}).status_code == 204
    assert code(lab.http.get(f"{url}/path")) == (404, "folder_not_found")
    found = trash(lab)
    assert [found[name]["path"] for name in ("a.txt", "b.txt", "c.txt")] == [
        ["Work"], ["Work", "2026"], ["Work", "2026"],
    ]  # fmt: skip

    folders = {restore(lab, file["id"]).json()["folder_id"] for file in (deep, earlier)}
    (new_year,) = folders  # Created once, then found.
    assert path(lab, new_year) == ["Work", "2026"]
    assert path(lab, restore(lab, top["id"]).json()["folder_id"]) == ["Work"]
    assert sorted(listed(lab, new_year)) == ["b.txt", "c.txt"]


def test_a_refused_restore_creates_no_folders(lab):
    folder = lab.new_folder("Ghost")
    stored = lab.upload("g.txt", b"1", folder["id"]).json()
    delete(lab, stored["id"])
    lab.http.delete(f"/api/folders/{folder['id']}")
    assert code(restore(lab, stored["id"], name="a/b")) == (400, "invalid_name")
    assert "Ghost" not in [f["name"] for f in lab.http.get("/api/folders").json()]


def test_deleting_forever_only_works_from_the_trash(lab):
    stored = lab.upload("secret.txt", b"gone").json()
    key = lab.key_of(stored["id"])
    assert code(lab.http.delete(f"/api/trash/{stored['id']}")) == (404, "file_not_found")
    delete(lab, stored["id"])
    assert lab.http.delete(f"/api/trash/{stored['id']}").status_code == 204
    assert code(restore(lab, stored["id"])) == (404, "file_not_found")

    # The bytes wait for the worker, and the check knows that.
    assert key in lab.object_keys()
    assert lab.consistency()[0] == 0
    lab.run_worker()
    assert key not in lab.object_keys()
    assert lab.sql("SELECT count(*) FROM object_deletions") == "0"


def test_the_trash_belongs_to_its_owner(lab):
    stored = lab.upload("mine.txt", b"m").json()
    with lab.as_owner("guest") as guest:
        assert code(guest.delete(f"/api/files/{stored['id']}")) == (404, "file_not_found")
        delete(lab, stored["id"])
        assert guest.get("/api/trash").json() == []
        assert guest.post(f"/api/trash/{stored['id']}/restore").status_code == 404
        assert guest.delete(f"/api/trash/{stored['id']}").status_code == 404
        folder = lab.new_folder("Not yours")
        url = f"/api/folders/{folder['id']}?with_contents=true"
        assert code(guest.delete(url)) == (404, "folder_not_found")
    assert restore(lab, stored["id"]).status_code == 200


def test_the_trash_is_read_page_by_page(lab):
    names = [f"page-{n}.txt" for n in range(5)]
    for name in names:
        delete(lab, lab.upload(name, b"p").json()["id"])
    seen, cursor = [], None
    while True:
        params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        answer = lab.http.get("/api/trash", params=params)
        seen += [file["original_name"] for file in answer.json()]
        if not (cursor := answer.headers.get("X-Next-Cursor")):
            break
    assert [name for name in seen if name in names] == names[::-1]
    assert len(seen) == len(set(seen))


@pytest.mark.parametrize("half", ["deleted_at = now()", "deleted_from = id", "deleted_path = '{}'"])
def test_the_database_refuses_a_half_deleted_file(lab, half):
    lab.upload("half.txt", b"h")
    lab.sql(f"UPDATE files SET {half} WHERE original_name = 'half.txt'", check=False)
    assert "half.txt" in listed(lab)
    assert lab.sql("SELECT count(*) FROM files WHERE deleted_from = id") == "0"
