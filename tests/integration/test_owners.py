"""Two owners share the stack and never see each other's data."""

import os
from uuid import uuid4

import pytest
from lab import PART


@pytest.fixture(scope="module")
def guest(lab):
    with lab.as_owner("guest") as client:
        yield client


@pytest.fixture(scope="module")
def mine(lab):
    """One folder, one file and one unfinished upload that belong to `local`."""
    folder = lab.new_folder("Private")
    stored = lab.upload("private.txt", b"secret", folder["id"]).json()
    content = os.urandom(PART + 10)
    upload = lab.start_upload("private.bin", content)
    lab.put_part(upload, content, 1)
    return {"folder": folder["id"], "file": stored["id"], "upload": upload["id"]}


def test_lists_show_only_the_owners_items(lab, guest, mine):
    for kind in ("files", "folders", "uploads"):
        assert guest.get(f"/api/{kind}").json() == []
    assert guest.get("/api/owners").json() == {"current": "guest", "owners": ["local", "guest"]}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/files/{file}/content", None),
        ("PATCH", "/api/files/{file}", {"name": "taken.txt"}),
        ("GET", "/api/files?folder_id={folder}", None),
        ("GET", "/api/folders?parent_id={folder}", None),
        ("GET", "/api/folders/{folder}/path", None),
        ("PATCH", "/api/folders/{folder}", {"name": "Taken"}),
        ("DELETE", "/api/folders/{folder}", None),
        ("GET", "/api/uploads/{upload}", None),
        ("POST", "/api/uploads/{upload}/complete", None),
        ("DELETE", "/api/uploads/{upload}", None),
    ],
)
def test_a_known_id_does_not_open_someone_elses_item(lab, guest, mine, method, path, body):
    """The answer is the same as for an id that never existed."""
    theirs = guest.request(method, path.format(**mine), json=body)
    nothing = guest.request(method, path.format(**dict.fromkeys(mine, uuid4())), json=body)
    assert theirs.status_code == nothing.status_code == 404
    assert theirs.json()["error"]["code"] == nothing.json()["error"]["code"]


def test_a_part_cannot_be_sent_into_someone_elses_upload(guest, mine):
    answer = guest.put(
        f"/api/uploads/{mine['upload']}/parts/2",
        content=b"x" * 10,
        headers={"X-Part-SHA256": "0" * 64},
    )
    assert answer.status_code == 404


def test_the_owner_still_has_everything_afterwards(lab, guest, mine):
    assert lab.http.get(f"/api/files/{mine['file']}/content").content == b"secret"
    assert lab.http.get(f"/api/uploads/{mine['upload']}").json()["status"] == "open"
    assert guest.post("/api/folders", json={"name": "Private"}).status_code == 201


def test_nobody_can_put_a_file_into_someone_elses_folder(lab, guest, mine):
    stored = guest.post("/api/files", files={"file": ("g.txt", b"guest")}).json()
    moved = guest.patch(f"/api/files/{stored['id']}", json={"folder_id": mine["folder"]})
    assert moved.status_code == 404
    # Even a mistake in our own code could not do it: the database refuses the pair.
    lab.sql(
        f"UPDATE files SET folder_id = '{mine['folder']}' WHERE id = '{stored['id']}'", check=False
    )
    assert lab.sql(f"SELECT folder_id FROM files WHERE id = '{stored['id']}'") == ""


def test_an_unknown_owner_is_refused(lab):
    with lab.as_owner("nobody") as client:
        answer = client.get("/api/files")
    assert answer.status_code == 400
    assert answer.json()["error"]["code"] == "unknown_owner"


def test_the_api_role_cannot_give_a_file_away(lab, mine):
    other = "00000000-0000-4000-8000-000000000002"
    lab.sql(f"UPDATE files SET owner_id = '{other}'", user="vaultora_app", check=False)
    owners = lab.sql(f"SELECT owner_id FROM files WHERE id = '{mine['file']}'")
    assert owners.endswith("0001")
