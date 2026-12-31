"""Every way in which the two stores can disagree."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.check import check, compare, remove_orphans

NOW = datetime.now(UTC)
OLD = NOW - timedelta(days=1)


def problems(stored, references):
    report = compare(stored, references, orphans_before=NOW - timedelta(hours=1))
    return report.missing, report.wrong_size, report.orphans, report.recent


def test_matching_stores_are_healthy():
    report = compare([("a", 5, OLD)], {"a": 5}, NOW)
    assert report.healthy
    assert (report.files, report.objects) == (1, 1)


def test_each_problem_is_named():
    assert problems([], {"a": 5}) == (["a"], [], [], 0)
    assert problems([("a", 4, OLD)], {"a": 5}) == ([], ["a"], [], 0)
    assert problems([("a", 5, OLD)], {}) == ([], [], ["a"], 0)


def test_a_young_object_without_a_row_is_not_called_an_orphan():
    assert problems([("a", 5, NOW)], {}) == ([], [], [], 1)


def test_an_unfinished_upload_is_neither_missing_nor_orphaned():
    assert problems([], {"a": None}) == ([], [], [], 0)
    assert problems([("a", 5, OLD)], {"a": None}) == ([], [], [], 0)


def test_an_empty_file_counts_as_a_file():
    assert problems([], {"a": 0}) == (["a"], [], [], 0)


class Store:
    """An object arrives between listing the store and reading the rows."""

    def __init__(self, late):
        self.late, self.deleted = late, []

    def stored(self):
        return iter([])

    def size_of(self, key):
        return 5 if key == self.late else None

    def delete(self, key):
        self.deleted.append(key)


class Rows:
    def __init__(self, keys):
        self.keys = keys

    def references(self):
        return dict.fromkeys(self.keys, 5)

    def is_referenced(self, key):
        return key in self.keys


def test_a_file_added_during_the_check_is_not_reported_as_missing():
    late, lost = str(uuid4()), str(uuid4())
    report = check(Rows([late, lost]), Store(late), older_than=0)
    assert report.missing == [lost]


def test_an_object_that_gained_a_row_since_the_check_is_kept():
    store = Store(late=None)
    assert remove_orphans(Rows(["kept"]), store, ["kept", "gone"]) == 1
    assert store.deleted == ["gone"]
