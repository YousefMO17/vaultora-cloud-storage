"""Two simulated devices, one vault. Whatever happens on the way, all three end up equal."""

import os
import random
import shutil
import subprocess
import sys

import pytest
from devices import settle
from lab import PART, ROOT, sha

from device.api import Offline
from device.engine import differences
from device.state import InUse, State


def versions(lab, name):
    return int(lab.sql(f"SELECT current_version FROM files WHERE original_name = '{name}'"
                       " AND deleted_at IS NULL"))  # fmt: skip


def test_new_changed_and_deleted_files_reach_the_other_device(pair):
    laptop, desktop = pair
    laptop.write("notes.txt", "first")
    laptop.write("Work/2026/plan.txt", "plan")
    (laptop.root / "Empty").mkdir()
    settle(laptop, desktop)
    assert desktop.tree() == laptop.tree() == {
        "notes.txt": b"first", "Work": None, "Work/2026": None,
        "Work/2026/plan.txt": b"plan", "Empty": None,
    }  # fmt: skip
    desktop.write("notes.txt", "second")
    (desktop.root / "Work/2026/plan.txt").unlink()
    (desktop.root / "Empty").rmdir()
    settle(desktop, laptop)
    assert laptop.tree() == {"notes.txt": b"second", "Work": None, "Work/2026": None}
    assert differences(laptop.root, desktop.root) == []


def test_a_second_round_does_nothing(pair):
    laptop, desktop = pair
    laptop.write("quiet.txt", "x")
    settle(laptop, desktop)
    said = len(laptop.said), len(desktop.said)
    assert (laptop.sync(), desktop.sync()) == (0, 0)
    assert (len(laptop.said), len(desktop.said)) == said


def test_a_rename_keeps_the_history_and_sends_no_bytes(pair, lab):
    laptop, desktop = pair
    laptop.write("Drafts/idea.txt", "good idea")
    settle(laptop, desktop)
    objects = lab.object_keys()
    (laptop.root / "Final").mkdir()
    (laptop.root / "Drafts/idea.txt").rename(laptop.root / "Final/paper.txt")
    (laptop.root / "Drafts").rmdir()
    settle(laptop, desktop)
    assert desktop.tree() == {"Final": None, "Final/paper.txt": b"good idea"}
    assert lab.object_keys() == objects
    assert "moved      Drafts/idea.txt -> Final/paper.txt" in desktop.said


def test_two_files_that_swapped_their_names(pair, lab):
    laptop, desktop = pair
    laptop.write("a.txt", "A")
    laptop.write("b.txt", "B")
    settle(laptop, desktop)
    ids = {file["original_name"]: file["id"] for file in lab.http.get("/api/files").json()}
    for file_id, name in ((ids["a.txt"], "x"), (ids["b.txt"], "a.txt"), (ids["a.txt"], "b.txt")):
        lab.http.patch(f"/api/files/{file_id}", json={"name": name})
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {"a.txt": b"B", "b.txt": b"A"}


def test_a_folder_that_was_renamed_and_moved_in_the_web_page(pair, lab):
    laptop, desktop = pair
    laptop.write("Old/deep/file.txt", "x")
    laptop.write("Archive/keep.txt", "y")
    settle(laptop, desktop)
    ids = {folder["name"]: folder["id"] for folder in lab.http.get("/api/folders").json()}
    lab.http.patch(f"/api/folders/{ids['Old']}", json={"name": "New", "parent_id": ids["Archive"]})
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {
        "Archive": None, "Archive/keep.txt": b"y", "Archive/New": None,
        "Archive/New/deep": None, "Archive/New/deep/file.txt": b"x",
    }  # fmt: skip


# Broken connections


@pytest.mark.parametrize("after", [False, True], ids=["request lost", "answer lost"])
def test_an_upload_whose_answer_never_came_is_not_done_twice(pair, lab, after):
    laptop, desktop = pair
    laptop.write("once.txt", "exactly once")
    with laptop.loses("upload", after=after), pytest.raises(Offline):
        laptop.sync()
    laptop.restart()  # Nothing but state.db knows about it now.
    settle(laptop, desktop)
    assert versions(lab, "once.txt") == 1
    assert desktop.tree() == {"once.txt": b"exactly once"}
    assert any(line.startswith("confirmed") for line in laptop.said) == after


def test_a_request_that_arrives_late_and_its_repetition_are_one(pair, lab):
    """The device asked, heard "not done", and sent again. Then both requests arrive."""
    laptop, desktop = pair
    laptop.write("late.txt", "slow line")
    real, on_the_way = laptop.api.upload, []

    def slow(*args):
        on_the_way.append(args)
        if len(on_the_way) == 1:
            raise Offline("The test holds this request back.")
        real(*on_the_way[0])
        return real(*args)

    laptop.api.upload = slow
    with pytest.raises(Offline):
        laptop.sync()
    settle(laptop, desktop)
    assert len(on_the_way) == 2
    assert versions(lab, "late.txt") == 1


def test_a_lost_answer_does_not_undo_what_came_after_it(pair, lab):
    """Sending version 1 again would hide the version that the other device made from it."""
    laptop, desktop = pair
    laptop.write("shared.txt", "one")
    with laptop.loses("upload", after=True), pytest.raises(Offline):
        laptop.sync()
    desktop.sync()
    desktop.write("shared.txt", "one and two")
    desktop.sync()
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {"shared.txt": b"one and two"}
    assert versions(lab, "shared.txt") == 2


def test_a_change_after_a_lost_answer_is_the_next_version(pair, lab):
    laptop, desktop = pair
    laptop.write("draft.txt", "one")
    with laptop.loses("upload", after=True), pytest.raises(Offline):
        laptop.sync()
    laptop.write("draft.txt", "one, improved")
    settle(laptop, desktop)
    assert versions(lab, "draft.txt") == 2
    assert desktop.tree() == {"draft.txt": b"one, improved"}


def test_a_page_of_changes_that_arrives_twice_changes_nothing(pair):
    laptop, desktop = pair
    for n in range(5):
        laptop.write(f"{n}.txt", str(n))
    settle(laptop, desktop)
    tree, said = desktop.tree(), len(desktop.said)
    desktop.state.set_note("cursor", None)  # As if no page had ever been saved.
    assert desktop.sync() == 0
    assert (desktop.tree(), len(desktop.said)) == (tree, said)


def test_a_download_that_breaks_off_leaves_the_old_file(pair):
    laptop, desktop = pair
    laptop.write("photo.bin", os.urandom(1000))
    settle(laptop, desktop)
    before = desktop.tree()
    laptop.write("photo.bin", os.urandom(300_000))
    laptop.sync()
    with desktop.loses("download", after=True), pytest.raises(Offline):
        desktop.sync()
    assert desktop.tree() == before
    settle(desktop)
    assert desktop.tree() == laptop.tree()


def test_a_damaged_download_is_thrown_away(pair):
    laptop, desktop = pair
    laptop.write("exact.txt", "exact")
    laptop.sync()
    real = desktop.api.download

    def damaged(file_id, version, target):
        real(file_id, version, target)
        target.write_bytes(b"exacT")
        return sha(b"exacT")

    desktop.api.download = damaged
    assert desktop.sync() == 0
    assert desktop.tree() == {}
    assert "damaged" in desktop.device.problems["exact.txt"]
    del desktop.api.download
    settle(desktop)
    assert desktop.tree() == {"exact.txt": b"exact"}


def test_a_large_file_continues_with_the_missing_parts(pair, lab):
    laptop, desktop = pair
    laptop.api.small_bytes = 1024
    content = os.urandom(2 * PART + 100)
    laptop.write("film.bin", content)
    real = laptop.api.send_parts

    def one_part(upload, source):
        yield next(real(upload, source))
        raise Offline("The test has cut the line.")

    laptop.api.send_parts = one_part
    with pytest.raises(Offline):
        laptop.sync()
    del laptop.api.send_parts
    laptop.restart()
    with laptop.loses("complete", after=True), pytest.raises(Offline):
        laptop.sync()
    settle(laptop, desktop)
    assert [line for line in laptop.said if line.startswith("part")] == [
        f"part       film.bin {n}/3" for n in (1, 2, 3)
    ]
    assert versions(lab, "film.bin") == 1
    assert desktop.tree() == {"film.bin": content}


def test_the_server_is_away_and_comes_back(pair, lab):
    laptop, desktop = pair
    laptop.write("a.txt", "before")
    settle(laptop, desktop)
    lab.compose("stop", "api")
    try:
        laptop.write("offline.txt", "written on the train")
        (desktop.root / "a.txt").unlink()
        for computer in pair:
            with pytest.raises(Offline):
                computer.sync()
    finally:
        lab.compose("start", "api")
        lab.wait_until_ready()
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {"offline.txt": b"written on the train"}


# Nobody's work is lost


def test_an_edit_wins_over_a_deletion(pair):
    laptop, desktop = pair
    laptop.write("a.txt", "x")
    laptop.write("Box/b.txt", "x")
    settle(laptop, desktop)
    (laptop.root / "a.txt").unlink()
    (laptop.root / "Box/b.txt").unlink()
    (laptop.root / "Box").rmdir()
    desktop.write("a.txt", "still needed")
    desktop.write("Box/new.txt", "also needed")
    laptop.sync()
    settle(desktop, laptop)
    wanted = {"a.txt": b"still needed", "Box": None, "Box/new.txt": b"also needed"}
    assert laptop.tree() == desktop.tree() == wanted


def test_a_deletion_that_arrives_after_an_edit_brings_the_file_back(pair):
    laptop, desktop = pair
    laptop.write("Box/b.txt", "x")
    settle(laptop, desktop)
    (laptop.root / "Box/b.txt").unlink()
    (laptop.root / "Box").rmdir()
    desktop.write("Box/b.txt", "edited first")
    desktop.sync()
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {"Box": None, "Box/b.txt": b"edited first"}


def test_a_deletion_waits_until_the_newer_version_was_seen(pair, lab):
    laptop, desktop = pair
    laptop.write("a.txt", "x")
    settle(laptop, desktop)
    desktop.write("a.txt", "a day of work")
    desktop.sync()
    (laptop.root / "a.txt").unlink()
    laptop.api.download = lambda *args: "damaged on the way"
    laptop.sync()
    assert versions(lab, "a.txt") == 2  # Still there, not in the trash.
    del laptop.api.download
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree() == {"a.txt": b"a day of work"}


def test_a_file_that_changes_during_the_round_is_not_replaced(pair):
    laptop, desktop = pair
    laptop.write("live.txt", "one")
    settle(laptop, desktop)
    laptop.write("live.txt", "two")
    laptop.sync()
    real = desktop.api.download

    def while_downloading(*args):
        desktop.write("live.txt", "typed at this very moment")
        return real(*args)

    desktop.api.download = while_downloading
    desktop.device._round()
    assert desktop.tree() == {"live.txt": b"typed at this very moment"}
    assert desktop.device.problems == {"live.txt": "live.txt has just changed."}


def test_a_restored_backup_starts_a_new_history(pair, lab):
    laptop, desktop = pair
    laptop.write("a.txt", "x")
    settle(laptop, desktop)
    lab.sql("UPDATE change_heads SET epoch = gen_random_uuid()")
    laptop.write("b.txt", "y")
    settle(laptop, desktop)
    assert any(line.startswith("start over") for line in desktop.said)
    assert laptop.tree() == desktop.tree() == {"a.txt": b"x", "b.txt": b"y"}
    assert versions(lab, "a.txt") == 1


def test_names_that_this_device_cannot_hold_are_reported(pair, lab):
    laptop, desktop = pair
    lab.upload("what?.txt", b"x")
    lab.upload("Same.txt", b"1")
    lab.upload("same.txt", b"2")
    lab.upload("fine.txt", b"x")
    settle(laptop, desktop)
    assert laptop.tree() == desktop.tree()
    assert sorted(laptop.tree(), key=str.lower)[0] == "fine.txt"
    assert len(laptop.tree()) == 2
    assert len(laptop.device.problems) == 2
    assert len(lab.http.get("/api/files").json()) == 4  # Not deleted because they are missing.


def test_only_one_program_at_a_time_may_sync_a_folder(pair):
    with pytest.raises(InUse):
        State(pair[0].root)


@pytest.mark.parametrize("seed", range(int(os.environ.get("SYNC_SEEDS", "3"))))
def test_random_work_with_random_breaks_always_converges(pair, lab, seed):
    """Neither the order of the work nor the moment of a break may matter in the end."""
    promised = set()  # Everything a user had on the disk when a sync said "done".
    replaced = set()  # Everything a user has replaced or deleted after seeing it.
    chance = random.Random(seed)  # noqa: S311  Repeatable, not secret.
    names = [f"{folder}{name}.txt" for folder in ("", "X/", "X/Y/", "Z/") for name in "abc"]
    breakable = ["changes", "upload", "download", "place_file", "delete_file", "create_folder"]
    for _ in range(25):
        computer = chance.choice(pair)
        path = chance.choice(names)
        file = computer.root / path
        action = chance.random()
        if file.exists() and action < 0.65:
            replaced.add(sha(file.read_bytes()))
        if action < 0.5 or not file.exists():
            computer.write(path, f"{chance.random()}")
        elif action < 0.65:
            file.unlink()
        elif action < 0.75 and file.parent != computer.root:
            replaced |= {sha(f.read_bytes()) for f in file.parent.rglob("*") if f.is_file()}
            shutil.rmtree(file.parent)
        else:
            target = computer.root / chance.choice(names)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                file.rename(target)
        if chance.random() < 0.6:
            present = {sha(content) for content in computer.tree().values() if content}
            cut = computer.loses(chance.choice(breakable), after=chance.random() < 0.5)
            with cut:
                try:
                    computer.sync()
                    promised |= present
                except Offline:
                    computer.restart()
    settle(*pair)
    # No silent overwrite: what nobody has replaced by hand is still a file, not only history.
    assert promised - replaced <= {sha(content) for content in pair[0].tree().values() if content}
    assert promised <= set(lab.sql("SELECT sha256 FROM versions").split())
    assert pair[0].tree() == pair[1].tree()
    assert differences(pair[0].root, pair[1].root) == []
    # And both are equal to the vault, not only to each other.
    seen = {}

    def walk(folder_id, prefix):
        inside = {"parent_id": folder_id} if folder_id else {}
        for folder in lab.http.get("/api/folders", params=inside).json():
            seen[prefix + folder["name"]] = None
            walk(folder["id"], f"{prefix}{folder['name']}/")
        inside = {"folder_id": folder_id} if folder_id else {}
        for file in lab.http.get("/api/files", params=inside).json():
            content = lab.http.get(f"/api/files/{file['id']}/content").content
            seen[prefix + file["original_name"]] = content

    walk(None, "")
    assert seen == pair[0].tree()
    assert lab.consistency()[0] == 0


def test_the_command_line(lab, tmp_path):
    def run(*args):
        done = subprocess.run(
            [sys.executable, "-m", "device", *args], cwd=ROOT, capture_output=True, text=True
        )
        return done.returncode, done.stdout

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    (first / "cli.txt").write_text("hello")
    where = ("--server", lab.url, "--owner", "guest")
    code, text = run("sync", str(first), *where)
    assert code == 0 and "sent       cli.txt (version 1)" in text
    code, text = run("compare", str(first), str(second))
    assert code != 0
    assert run("sync", str(second), *where)[0] == 0
    assert run("sync", str(second))[1].strip() == "in sync    0 change(s)"  # It remembers where.
    code, text = run("compare", str(first), str(second))
    assert (code, text.strip()) == (0, "Identical: same folders, same files, same bytes.")
    assert "pending    nothing" in run("status", str(first))[1]
    # Both edit the same version, and the second one decides on the command line.
    (first / "cli.txt").write_text("hello from the first")
    (second / "cli.txt").write_text("hello from the second")
    run("sync", str(first))
    code, text = run("sync", str(second))
    assert "conflict   cli.txt: yours is kept as cli (conflict from second).txt" in text
    code, text = run("conflicts", str(second))
    assert code == 0 and "original   cli.txt (version 2)" in text
    assert "other      cli (conflict from second).txt (version 1)" in text
    assert "sent by second, made from version 1" in text and "1 conflict(s)" in text
    assert run("resolve", str(second), "--file", "cli.txt")[0] == 2  # Keep which one?
    assert run("resolve", str(second), "--file", "no.txt", "--keep", "both")[0] == 1
    code, text = run("resolve", str(second), "--file", "cli.txt", "--keep", "other")
    assert code == 0 and "resolved   cli.txt: kept other" in text
    assert (second / "cli.txt").read_text() == "hello from the second"
    assert run("conflicts", str(second))[1].strip() == "0 conflict(s)"
    run("sync", str(first))
    assert run("compare", str(first), str(second))[0] == 0

    code, _ = run("sync", str(first), "--server", "http://127.0.0.1:1")
    assert code == 1  # Another server would look like a vault where all was deleted.
    code, text = run("sync", str(tmp_path / "third"), "--server", "http://127.0.0.1:1")
    assert code == 2 and "offline" in text
