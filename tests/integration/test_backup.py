"""Versions protect against a wrong change. Only a copy elsewhere survives losing the vault."""

import json
import os
import subprocess

import httpx
from lab import PART, free_port


def volumes(project):
    label = f"label=com.docker.compose.project={project}"
    command = ["docker", "volume", "ls", "--quiet", "--filter", label]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.split()


def test_a_backup_restores_files_versions_and_trash_elsewhere(lab, tmp_path):
    folder = lab.new_folder("Work")
    file_id = lab.upload("plan.txt", b"first", folder["id"]).json()["id"]
    lab.upload("plan.txt", b"second", folder["id"])
    gone = lab.upload("trashed.txt", b"trash").json()["id"]
    lab.http.delete(f"/api/files/{gone}")
    # A backup is often older than the retention. The copy must not clean itself up.
    lab.sql(
        "UPDATE versions SET replaced_at = now() - interval '1 year' WHERE replaced_at IS NOT NULL"
    )
    lab.sql("UPDATE files SET deleted_at = now() - interval '1 year' WHERE deleted_at IS NOT NULL")
    body = os.urandom(PART + 1)
    upload = lab.start_upload("half.bin", body)
    lab.put_part(upload, body, 1)

    known = lab.http.get("/api/changes", params={"cursor": "now"}).json()["cursor"]
    target = tmp_path / "monday"
    saved = lab.backup("save", str(target))
    assert saved.returncode == 0, saved.stderr
    assert json.loads((target / "backup.json").read_text("utf-8"))["bytes"]["objects.tar"] > 0
    assert "worker" in lab.compose("ps", "--services", "--status", "running")
    assert lab.backup("save", str(target)).returncode != 0  # Never over an older backup.

    # The mistake that versions cannot repair: rows and bytes are both gone.
    lab.sql("TRUNCATE files, versions, folders CASCADE")

    project, port = f"{lab.project}-back", free_port()
    where = ("--project", project, "--port", str(port))
    try:
        restored = lab.backup("restore", str(target), *where)
        assert restored.returncode == 0, restored.stdout + restored.stderr
        # The restore waited for a healthy worker, so its first round is already over.
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as copy:
            content = f"/api/files/{file_id}/content"
            assert copy.get(content).content == b"second"
            assert copy.get(content, params={"version": 1}).content == b"first"
            assert [f["id"] for f in copy.get("/api/trash").json()] == [gone]
            assert copy.get("/api/uploads").json() == []  # Its parts are not in the backup.
            # A device that has seen later changes must not believe that it is up to date.
            assert copy.get("/api/changes", params={"cursor": known}).status_code == 410
        again = lab.backup("restore", str(target), *where)
        assert again.returncode != 0
        assert "already has data" in again.stderr
    finally:
        lab.compose("--project-name", project, "down", "--volumes")
    assert volumes(project) == []


def test_a_drill_notices_a_damaged_backup_and_cleans_up(lab, tmp_path):
    lab.upload("proof.txt", b"these exact bytes")
    target = tmp_path / "tuesday"
    assert lab.backup("save", str(target)).returncode == 0
    before = subprocess.run(
        ["docker", "volume", "ls", "--quiet"], capture_output=True, text=True, check=True
    ).stdout

    archive = target / "objects.tar"
    archive.write_bytes(archive.read_bytes().replace(b"these exact bytes", b"those exact bytes"))
    drill = lab.backup("drill", str(target))
    assert (drill.returncode, "damaged: files/" in drill.stdout) == (1, True), (
        drill.stdout + drill.stderr[-1500:]
    )
    assert "FAILED" in drill.stdout
    after = subprocess.run(
        ["docker", "volume", "ls", "--quiet"], capture_output=True, text=True, check=True
    ).stdout
    assert [name for name in after.split() if "drill" in name and name not in before] == []


def test_an_unfinished_backup_is_refused(lab, tmp_path):
    (tmp_path / "database.dump").write_bytes(b"")
    refused = lab.backup("drill", str(tmp_path))
    assert refused.returncode != 0
    assert "no complete backup" in refused.stderr
