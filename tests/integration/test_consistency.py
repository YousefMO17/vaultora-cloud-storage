"""Damage each store on purpose and see whether the check names it."""

import os

import pytest
from lab import PART


@pytest.fixture(autouse=True)
def healthy(lab):
    """Every test starts from two stores that agree."""
    status, report = lab.consistency()
    assert status == 0, report


def test_a_lost_object_is_reported(lab):
    stored = lab.upload("lost.txt", b"soon gone").json()
    key = lab.key_of(stored["id"])
    lab.delete_object(key)
    status, report = lab.consistency()
    assert status == 1
    assert f"missing: {key}" in report
    answer = lab.http.get(f"/api/files/{stored['id']}/content")
    assert (answer.status_code, answer.json()["error"]["code"]) == (500, "object_missing")
    lab.put_object(key, "soon gone")


def test_an_object_of_the_wrong_size_is_reported(lab):
    stored = lab.upload("short.txt", b"complete").json()
    key = lab.key_of(stored["id"])
    lab.put_object(key, "comp")
    status, report = lab.consistency()
    assert (status, f"wrong_size: {key}" in report) == (1, True)
    lab.put_object(key, "complete")


def test_reading_every_byte_finds_what_the_size_hides(lab):
    stored = lab.upload("rotten.txt", b"original").json()
    key = lab.key_of(stored["id"])
    lab.put_object(key, "0riginal")
    assert lab.consistency()[0] == 0  # Same size, so the quick check sees nothing.
    status, report = lab.consistency("--older-than", "0", "--read")
    assert (status, f"damaged: {key}" in report) == (1, True)
    lab.put_object(key, "original")
    assert lab.consistency("--older-than", "0", "--read")[0] == 0


def test_an_orphan_is_removed_only_on_request_and_only_when_old(lab):
    kept = lab.upload("kept.txt", b"kept").json()
    lab.put_object("files/orphan", "nobody knows me")

    status, report = lab.consistency("--older-than", "3600", "--remove-orphans")
    assert status == 0
    assert "too recent to judge     2" not in report
    assert "files/orphan" in lab.object_keys()

    assert "orphans: files/orphan" in lab.consistency()[1]
    assert "files/orphan" in lab.object_keys()

    status, report = lab.consistency("--older-than", "0", "--remove-orphans")
    assert (status, "orphans removed         1" in report) == (0, True)
    assert "files/orphan" not in lab.object_keys()
    assert lab.key_of(kept["id"]) in lab.object_keys()


def test_the_orphan_of_a_database_outage_is_found_and_removed(lab):
    """The known gap of milestone 01, closed."""
    before = lab.object_keys()
    assert lab.crash_database_during_upload("unlucky.txt").status_code == 503
    (orphan,) = lab.object_keys() - before
    assert f"orphans: {orphan}" in lab.consistency()[1]
    assert lab.consistency("--older-than", "0", "--remove-orphans")[0] == 0
    assert lab.object_keys() == before


def test_an_upload_that_died_between_joining_and_publishing_is_not_an_orphan(lab):
    content = os.urandom(PART + 10)
    upload = lab.start_upload("almost.bin", content)
    for number in (1, 2):
        lab.put_part(upload, content, number)
    lab.sql(f"UPDATE uploads SET status = 'completing' WHERE id = '{upload['id']}'")
    key = f"files/{upload['id']}"
    lab._in_api("store.join_parts(args[0], args[1])", key, lab.unfinished_storage()[key])
    status, report = lab.consistency("--older-than", "0", "--remove-orphans")
    assert (status, "orphans removed         0" in report) == (0, True)
    assert lab.complete(upload).status_code == 201


def test_the_check_says_when_it_could_not_run(lab):
    lab.compose("stop", "objects")
    try:
        status, report = lab.consistency()
    finally:
        lab.compose("start", "objects")
    lab.wait_until_ready()
    assert status == 2
    assert "The object store is unavailable" in report
