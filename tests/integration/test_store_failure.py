"""Failures on the bytes side: a missing object and a real outage."""


def test_missing_object_is_reported_without_hurting_other_files(lab):
    lost = lab.upload("lost.txt", b"lost").json()
    kept = lab.upload("kept.txt", b"kept").json()
    lab.delete_object(lab.key_of(lost["id"]))

    response = lab.http.get(f"/api/files/{lost['id']}/content")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "object_missing"
    assert lab.http.get(f"/api/files/{kept['id']}/content").content == b"kept"


def test_object_store_outage_then_recovery(lab):
    stored = lab.upload("before-store-outage.txt", b"safe").json()
    rows = lab.sql("SELECT count(*) FROM files")
    lab.compose("stop", "objects")
    try:
        assert lab.http.get("/health/ready").json()["checks"]["object_store"] == "unavailable"
        assert lab.http.get("/api/files").status_code == 200
        assert lab.http.get(f"/api/files/{stored['id']}/content").status_code == 503
        assert lab.upload("during-store-outage.txt", b"no").status_code == 503
        assert lab.sql("SELECT count(*) FROM files") == rows
    finally:
        lab.compose("start", "objects")
    lab.wait_until_ready()
    assert lab.http.get(f"/api/files/{stored['id']}/content").content == b"safe"
