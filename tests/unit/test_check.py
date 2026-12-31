"""Every way in which the two stores can disagree."""

from datetime import UTC, datetime, timedelta

from app.check import check, compare, remove_orphans

NOW = datetime.now(UTC)
OLD = NOW - timedelta(days=1)


def problems(stored, references):
    report = compare(references, stored, references, orphans_before=NOW - timedelta(hours=1))
    return report.missing, report.wrong_size, report.orphans, report.recent


def test_matching_stores_are_healthy():
    report = compare({"a": 5}, [("a", 5, OLD)], {"a": 5}, NOW)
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


def test_a_file_that_arrives_during_the_check_is_not_reported():
    """Its object may be older than the end of the listing or newer. Both are fine."""
    for listed in ([], [("new", 5, OLD)]):
        assert compare({}, listed, {"new": 5}, NOW).healthy


def test_a_file_that_leaves_during_the_check_is_not_missing():
    assert compare({"gone": 5}, [], {}, NOW).healthy


class Stores:
    """Both stores at once. A new file is added while the objects are listed."""

    def __init__(self):
        self.rows, self.deleted = {"lost": 5}, []

    def references(self):
        return dict(self.rows)

    def is_referenced(self, key):
        return key in self.rows

    def stored(self):
        self.rows["late"] = 5
        yield "orphan", 5, OLD

    def delete(self, key):
        self.deleted.append(key)


def test_the_check_reads_the_rows_on_both_sides_of_the_listing():
    stores = Stores()
    report = check(stores, stores, older_than=0)
    assert (report.missing, report.orphans) == (["lost"], ["orphan"])


def test_an_object_that_gained_a_row_since_the_check_is_kept():
    stores = Stores()
    assert remove_orphans(stores, stores, ["lost", "orphan"]) == 1
    assert stores.deleted == ["orphan"]
