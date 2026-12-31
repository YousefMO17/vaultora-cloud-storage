"""The parts of the device that need no server."""

import pytest

from device.disk import name_problem, scan
from device.engine import Device, place
from device.state import Pending, Remote, State, Synced


@pytest.mark.parametrize("name", ["a.txt", ".hidden", "تقرير.pdf", "console.log", "a b", "nul2"])
def test_names_that_travel(name):
    assert name_problem(name) is None


@pytest.mark.parametrize(
    "name",
    ["", " a", "a ", "a.", "..", "a/b", "a\\b", "a:b", "b?", "NUL", "con.txt", "a\n", ".Vaultora"],
)  # fmt: skip
def test_names_that_stay(name):
    assert name_problem(name)


def test_every_item_gets_a_path_from_its_folders():
    items = [
        Remote("3", "file", "2", "plan.txt"),
        Remote("2", "folder", "1", "2026"),
        Remote("1", "folder", None, "Work"),
        Remote("4", "file", "missing", "lost.txt"),
    ]
    placed, refused = place(items)
    assert {id_: here.path for id_, here in placed.items()} == {
        "1": "Work", "2": "Work/2026", "3": "Work/2026/plan.txt",
    }  # fmt: skip
    assert list(refused) == ["4"]


def test_a_dangerous_name_never_becomes_a_path():
    """The server is not trusted with the rest of the disk."""
    placed, refused = place([
        Remote("1", "folder", None, ".."),
        Remote("2", "file", "1", "startup.txt"),
        Remote("3", "file", None, "../../startup.txt"),
    ])  # fmt: skip
    assert placed == {}
    assert set(refused) == {"1", "2", "3"}


def test_equal_names_are_decided_the_same_way_every_time():
    items = [Remote("b", "file", None, "A.txt"), Remote("a", "file", None, "a.txt")]
    for order in (items, items[::-1]):
        placed, refused = place(order)
        assert (list(placed), list(refused)) == (["a"], ["b"])


def test_the_scan_reads_only_what_may_have_changed(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"new")
    seen = (tmp_path / "a.txt").stat()
    known = Synced("1", "file", "a.txt", 1, 3, "remembered", seen.st_mtime_ns)
    assert scan(tmp_path, {"a.txt": known}).files["a.txt"].sha256 == "remembered"
    other = Synced("1", "file", "a.txt", 1, 3, "remembered", seen.st_mtime_ns - 1)
    assert scan(tmp_path, {"a.txt": other}).files["a.txt"].sha256 != "remembered"


def test_state_survives_a_restart_and_a_crash_in_the_middle(tmp_path):
    state = State(tmp_path)
    state.pending = Pending("a.txt", "0" * 64, "operation")
    with pytest.raises(ZeroDivisionError), state.together():
        state.save_remote(Remote("1", "file", None, "a.txt"))
        state.set_note("cursor", "later")
        raise ZeroDivisionError
    state.close()
    state = State(tmp_path)
    assert state.pending == Pending("a.txt", "0" * 64, "operation")
    assert (state.remote(), state.note("cursor")) == ([], None)
    state.close()


def test_memory_and_file_say_the_same(tmp_path):
    state = State(tmp_path)
    for item in (
        Synced("1", "file", "a.txt"), Synced("2", "file", "b.txt"),
        Synced("1", "file", "c.txt"), Synced("2", "file", "c.txt"),
    ):  # fmt: skip
        state.save_synced(item)
    state.save_synced(Synced("3", "folder", "X"))
    with pytest.raises(ZeroDivisionError), state.together():
        state.drop_synced("3")
        raise ZeroDivisionError
    for _ in range(2):
        assert set(state.synced("file")) == {"2"}
        assert state.synced_as("1") is None and state.synced_at("a.txt") is None
        assert (state.synced_at("c.txt").id, state.synced_at("X").id) == ("2", "3")
        state.close()
        state = State(tmp_path)
    state.close()


def test_a_quiet_round_does_not_ask_the_file_again_for_every_item(tmp_path):
    """500 files once took 1.3 seconds, because each of them read the whole table."""

    class NothingNew:
        def changes(self, cursor):
            return {"items": [], "cursor": "same", "more": False}

    state = State(tmp_path)
    for n in range(300):
        (tmp_path / f"{n}.txt").write_bytes(b"x")
        seen = (tmp_path / f"{n}.txt").stat().st_mtime_ns
        state.save_remote(Remote(str(n), "file", None, f"{n}.txt", 1, 1, "hash"))
        state.save_synced(Synced(str(n), "file", f"{n}.txt", 1, 1, "hash", seen))
    statements = []
    state._db.set_trace_callback(statements.append)
    assert Device(tmp_path, NothingNew(), state, print).sync() == 0
    assert len(statements) < 10
    state.close()
