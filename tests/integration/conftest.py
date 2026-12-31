"""Fixtures that more than one file of integration tests needs."""

import pytest
from devices import Computer, settle


@pytest.fixture
def pair(lab, tmp_path):
    """Two devices that agree with an empty vault."""
    for file in lab.http.get("/api/files", params={"limit": 200}).json():
        lab.http.delete(f"/api/files/{file['id']}")
    for folder in lab.http.get("/api/folders", params={"limit": 200}).json():
        lab.http.delete(f"/api/folders/{folder['id']}", params={"with_contents": True})
    computers = [Computer(tmp_path / name, lab.url) for name in ("laptop", "desktop")]
    settle(*computers)
    assert [computer.tree() for computer in computers] == [{}, {}]
    yield computers
    for computer in computers:
        computer.state.close()
