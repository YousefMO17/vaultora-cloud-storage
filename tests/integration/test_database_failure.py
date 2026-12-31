"""Failures on the metadata side: a rejected row and a real outage."""


def test_rejected_row_removes_the_object_that_was_just_written(lab):
    before = lab.object_keys()
    lab.sql("REVOKE INSERT ON files FROM vaultora_app")
    try:
        response = lab.upload("rejected.txt", b"rejected")
    finally:
        lab.sql("GRANT INSERT ON files TO vaultora_app")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert lab.object_keys() == before
    events = [event["event"] for event in lab.events(response.headers["x-request-id"])]
    assert events == ["object_stored", "upload_compensated", "unhandled_error", "request"]


def test_database_outage_then_recovery(lab):
    stored = lab.upload("before-db-outage.txt", b"safe").json()
    before = lab.object_keys()
    lab.compose("stop", "db")
    try:
        assert lab.http.get("/health/live").status_code == 200
        ready = lab.http.get("/health/ready")
        assert ready.status_code == 503
        assert ready.json()["checks"] == {"database": "unavailable", "object_store": "ok"}
        assert lab.http.get("/api/files").status_code == 503
        failed = lab.upload("during-db-outage.txt", b"orphan")
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "dependency_unavailable"
    finally:
        lab.compose("start", "db")
    lab.wait_until_ready()

    # The owner is looked up first, so nothing was stored for the refused upload.
    assert lab.object_keys() == before
    names = [file["original_name"] for file in lab.http.get("/api/files").json()]
    assert "during-db-outage.txt" not in names
    assert lab.http.get(f"/api/files/{stored['id']}/content").content == b"safe"


def test_database_crash_between_bytes_and_row_leaves_a_logged_orphan(lab):
    """The honest remaining gap. The consistency check finds what is left here."""
    before = lab.object_keys()
    failed = lab.crash_database_during_upload("unlucky.txt")
    assert failed.status_code == 503
    events = lab.events(failed.headers["x-request-id"])
    orphan_id = next(event["file_id"] for event in events if event["event"] == "orphan_possible")
    assert lab.object_keys() - before == {f"files/{orphan_id}"}
    names = [file["original_name"] for file in lab.http.get("/api/files").json()]
    assert "unlucky.txt" not in names
