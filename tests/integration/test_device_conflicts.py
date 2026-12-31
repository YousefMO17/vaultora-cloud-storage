"""Two devices edit the same file without a connection. Both results must survive, visibly."""

import os

import pytest
from devices import settle

from device.api import Offline
from device.engine import differences

COPY = "both (conflict from desktop).txt"


def edit_on_both(pair, name="both.txt"):
    """The laptop is back online first. The desktop still thinks that version 1 is current."""
    laptop, desktop = pair
    laptop.write(name, "base")
    settle(laptop, desktop)
    laptop.write(name, "from the laptop")
    desktop.write(name, "from the desktop")
    laptop.sync()


def only_conflict(lab):
    (conflict,) = lab.http.get("/api/conflicts").json()
    return conflict


def decide(lab, keep):
    conflict = only_conflict(lab)
    seen = {f"{half}_version": conflict[half]["version"] for half in ("original", "other")}
    answer = lab.http.post(f"/api/conflicts/{conflict['id']}/resolve", json={"keep": keep} | seen)
    assert answer.status_code == 200, answer.text


def test_both_edits_are_files_on_both_devices(pair, lab):
    laptop, desktop = pair
    edit_on_both(pair)
    settle(desktop, laptop)
    wanted = {"both.txt": b"from the laptop", COPY: b"from the desktop"}
    assert laptop.tree() == desktop.tree() == wanted
    assert f"conflict   both.txt: yours is kept as {COPY}" in desktop.said
    conflict = only_conflict(lab)
    assert (conflict["device"], conflict["base_version"]) == ("desktop", 1)
    assert conflict["original"]["version"] == 2


@pytest.mark.parametrize(
    ("keep", "wanted"),
    [
        ("original", {"both.txt": b"from the laptop"}),
        ("other", {"both.txt": b"from the desktop"}),
        ("both", {"both.txt": b"from the laptop", COPY: b"from the desktop"}),
    ],
)
def test_a_decision_reaches_both_devices(pair, lab, keep, wanted):
    laptop, desktop = pair
    edit_on_both(pair)
    settle(desktop, laptop)
    decide(lab, keep)
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == wanted
    assert lab.http.get("/api/conflicts").json() == []


def test_two_new_files_with_the_same_name(pair, lab):
    laptop, desktop = pair
    laptop.write("both.txt", "A")
    desktop.write("both.txt", "B")
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {"both.txt": b"A", COPY: b"B"}
    assert only_conflict(lab)["base_version"] is None


def test_the_same_edit_on_both_devices_is_no_conflict(pair, lab):
    laptop, desktop = pair
    edit_on_both(pair)
    desktop.write("both.txt", "from the laptop")
    settle(desktop, laptop)
    assert laptop.tree() == desktop.tree() == {"both.txt": b"from the laptop"}
    assert lab.http.get("/api/conflicts").json() == []


def test_an_edit_that_arrives_between_asking_and_sending(pair, lab):
    """The device has just heard "nothing new". Only the server can see this one."""
    laptop, desktop = pair
    laptop.write("both.txt", "base")
    settle(laptop, desktop)
    desktop.write("both.txt", "from the desktop")
    real = desktop.api.upload

    def in_between(*args):
        laptop.write("both.txt", "from the laptop")
        laptop.sync()
        desktop.api.upload = real
        return real(*args)

    desktop.api.upload = in_between
    settle(desktop, laptop)
    wanted = {"both.txt": b"from the laptop", COPY: b"from the desktop"}
    assert laptop.tree() == desktop.tree() == wanted


def test_an_edit_that_arrives_just_before_a_deletion(pair, lab):
    """In milestone 05 this edit went into the trash together with the file."""
    laptop, desktop = pair
    laptop.write("both.txt", "base")
    settle(laptop, desktop)
    (desktop.root / "both.txt").unlink()
    real = desktop.api.delete_file

    def in_between(*args):
        laptop.write("both.txt", "a day of work")
        laptop.sync()
        desktop.api.delete_file = real
        return real(*args)

    desktop.api.delete_file = in_between
    settle(desktop, laptop)
    assert laptop.tree() == desktop.tree() == {"both.txt": b"a day of work"}


@pytest.mark.parametrize("after", [False, True], ids=["request lost", "answer lost"])
def test_a_conflict_whose_answer_never_came(pair, lab, after):
    laptop, desktop = pair
    edit_on_both(pair)
    with desktop.loses("upload", after=after), pytest.raises(Offline):
        desktop.sync()
    desktop.restart()
    settle(desktop, laptop)
    wanted = {"both.txt": b"from the laptop", COPY: b"from the desktop"}
    assert laptop.tree() == desktop.tree() == wanted  # One copy, not two.


def test_large_files_in_conflict(pair, lab):
    laptop, desktop = pair
    laptop.api.small_bytes = desktop.api.small_bytes = 1024
    contents = [os.urandom(3000) for _ in range(3)]
    laptop.write("both.txt", contents[0])
    settle(laptop, desktop)
    laptop.write("both.txt", contents[1])
    desktop.write("both.txt", contents[2])
    laptop.sync()
    settle(desktop, laptop)
    assert laptop.tree() == desktop.tree() == {"both.txt": contents[1], COPY: contents[2]}


def test_a_rename_here_and_an_edit_there_are_no_conflict(pair, lab):
    laptop, desktop = pair
    laptop.write("both.txt", "base")
    settle(laptop, desktop)
    file = lab.http.get("/api/files").json()[0]
    lab.http.patch(f"/api/files/{file['id']}", json={"name": "renamed.txt"})
    desktop.write("both.txt", "edited")
    settle(desktop, laptop)
    assert laptop.tree() == desktop.tree() == {"renamed.txt": b"edited"}
    assert lab.http.get("/api/conflicts").json() == []


def test_a_renamed_file_meets_a_new_one_with_that_name(pair, lab):
    """They only share a name. Neither may become a version of the other."""
    laptop, desktop = pair
    laptop.write("old.txt", "the renamed one")
    settle(laptop, desktop)
    file = lab.http.get("/api/files").json()[0]
    lab.http.patch(f"/api/files/{file['id']}", json={"name": "both.txt"})
    desktop.write("both.txt", "something else")
    settle(desktop, laptop)
    wanted = {"both.txt": b"the renamed one", COPY: b"something else"}
    assert laptop.tree() == desktop.tree() == wanted


def test_editing_goes_on_while_the_conflict_is_open(pair, lab):
    laptop, desktop = pair
    edit_on_both(pair)
    settle(desktop, laptop)
    laptop.write("both.txt", "the laptop goes on")
    desktop.write(COPY, "the desktop goes on")
    settle(laptop, desktop)
    wanted = {"both.txt": b"the laptop goes on", COPY: b"the desktop goes on"}
    assert laptop.tree() == desktop.tree() == wanted
    conflict = only_conflict(lab)
    assert (conflict["original"]["version"], conflict["other"]["version"]) == (3, 2)
    assert differences(laptop.root, desktop.root) == []
