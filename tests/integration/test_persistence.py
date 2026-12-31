"""What survives when every container is removed."""


def test_files_survive_removing_and_recreating_every_container(lab):
    stored = lab.upload("notes.txt", b"Hello Youssef").json()
    lab.compose("down")
    assert lab.compose("ps", "--all", "--quiet").strip() == ""
    lab.up()
    assert stored in lab.http.get("/api/files").json()
    assert lab.http.get(f"/api/files/{stored['id']}/content").content == b"Hello Youssef"
