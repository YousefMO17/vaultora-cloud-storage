"""What the worker may remove for good, and what it must leave alone."""

from concurrent.futures import ThreadPoolExecutor

LONG_AGO = "now() - interval '31 days'"  # The limit is 30 days.


def age_versions(lab, file_id, *numbers):
    for number in numbers:
        lab.sql(
            f"UPDATE versions SET replaced_at = {LONG_AGO}"
            f" WHERE file_id = '{file_id}' AND number = {number}"
        )


def numbers(lab, file_id):
    return [v["number"] for v in lab.http.get(f"/api/files/{file_id}/versions").json()]


def write(lab, name, *bodies):
    for body in bodies:
        file_id = lab.upload(name, body).json()["id"]
    return file_id


def test_old_versions_expire_and_the_current_one_never_does(lab):
    file_id = write(lab, "diary.txt", b"1", b"2", b"3")
    lab.sql(f"UPDATE versions SET created_at = {LONG_AGO} WHERE file_id = '{file_id}'")
    age_versions(lab, file_id, 1)
    old, kept = lab.key_of(file_id, 1), {lab.key_of(file_id, n) for n in (2, 3)}
    lab.run_worker()
    assert numbers(lab, file_id) == [3, 2]
    assert old not in lab.object_keys()
    assert kept <= lab.object_keys()
    assert lab.http.get(f"/api/files/{file_id}/content", params={"version": 1}).status_code == 404
    assert write(lab, "diary.txt", b"4") == file_id
    assert numbers(lab, file_id) == [4, 3, 2]  # A number is never used twice.


def test_bytes_stay_while_a_restored_version_uses_them(lab):
    file_id = write(lab, "shared.txt", b"keep me", b"other")
    lab.http.post(f"/api/files/{file_id}/versions/1/restore")
    key = lab.key_of(file_id, 1)
    age_versions(lab, file_id, 1, 2)
    lab.run_worker()
    assert numbers(lab, file_id) == [3]
    assert key in lab.object_keys()
    assert lab.http.get(f"/api/files/{file_id}/content").content == b"keep me"
    assert lab.consistency()[0] == 0


def test_the_trash_empties_itself_after_its_time(lab):
    old, fresh = write(lab, "old.txt", b"a", b"b"), write(lab, "fresh.txt", b"c")
    keys = {lab.key_of(old, 1), lab.key_of(old, 2)}
    for file_id in (old, fresh):
        lab.http.delete(f"/api/files/{file_id}")
    lab.sql(f"UPDATE files SET deleted_at = {LONG_AGO} WHERE id = '{old}'")
    lab.run_worker()
    left = [file["id"] for file in lab.http.get("/api/trash").json()]
    assert (old in left, fresh in left) == (False, True)
    assert not keys & lab.object_keys()
    assert lab.key_of(fresh) in lab.object_keys()


def test_retention_skips_a_file_that_is_being_changed(lab):
    file_id = write(lab, "locked.txt", b"1", b"2")
    age_versions(lab, file_id, 1)
    hold = f"BEGIN; SELECT id FROM files WHERE id = '{file_id}' FOR UPDATE; SELECT pg_sleep(8)"
    with ThreadPoolExecutor(1) as pool:
        holding = pool.submit(lab.sql, hold)
        lab.wait_for(
            lambda: (
                lab.sql("SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep'") != "0"
            )
        )
        lab.run_worker()
        during = lab.sql(f"SELECT count(*) FROM versions WHERE file_id = '{file_id}'")
        assert not holding.done()
        holding.result()
    assert during == "2"
    lab.run_worker()
    assert numbers(lab, file_id) == [2]


def test_a_store_outage_delays_the_deletion_and_forgets_nothing(lab):
    file_id = write(lab, "outage.txt", b"bytes")
    key = lab.key_of(file_id)
    lab.http.delete(f"/api/files/{file_id}")
    lab.compose("stop", "objects")
    try:
        # Only the database is needed to delete for good. The bytes can wait.
        assert lab.http.delete(f"/api/trash/{file_id}").status_code == 204
        assert "cleanup_failed" in lab.run_worker(check=False)
    finally:
        lab.compose("start", "objects")
        lab.wait_until_ready()
    assert key in lab.object_keys()
    lab.run_worker()
    assert key not in lab.object_keys()


def test_more_rows_than_one_batch_are_finished_in_one_round(lab):
    file_id = write(lab, "many.txt", b"current")
    lab.sql(
        f"""
        INSERT INTO versions (file_id, number, object_key, size_bytes, sha256, content_type,
                              replaced_at)
        SELECT '{file_id}', n, '{lab.key_of(file_id)}', 7, repeat('a', 64), 'x/y', {LONG_AGO}
        FROM generate_series(2, 1201) AS n
        """
    )
    assert '"versions_expired": 1200' in lab.run_worker()
    assert numbers(lab, file_id) == [1]
