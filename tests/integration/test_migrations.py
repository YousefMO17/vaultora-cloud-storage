"""Upgrading a database that already holds data. Every database here is disposable."""

import pytest
from lab import Lab

STATUS = ("python", "-m", "app.migrate", "--status")
FILE = "11111111-1111-4111-8111-111111111111"
UPLOAD = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def old(released):
    """A database as version 0.1 or 0.2 left it: its tables, some rows and no history."""
    stack = Lab()
    try:
        stack.compose("up", "--detach", "--wait", "db")
        stack.compose("build", "migrate")
        stack.migrate("python", "-m", "app.migrate", "--target", str(released))
        stack.sql("DROP TABLE schema_migrations")
        stack.sql(
            f"""
            INSERT INTO files (id, original_name, object_key, size_bytes, sha256, content_type)
            VALUES ('{FILE}', 'old.txt', 'files/{FILE}', 3, repeat('a', 64), 'text/plain')
            """
        )
        if released == 2:
            stack.sql(
                f"""
            INSERT INTO uploads (id, original_name, content_type, size_bytes, part_bytes,
                                 storage_upload_id)
            VALUES ('{UPLOAD}', 'old.bin', 'x/y', 9000000, 8388608, 'storage')
            """
            )
        yield stack
    finally:
        stack.destroy()


def versions(stack):
    return stack.sql(
        "SELECT string_agg(version::text, ',' ORDER BY version) FROM schema_migrations"
    )


@pytest.mark.parametrize("released", [1, 2])
def test_an_old_database_is_upgraded_only_when_asked(old, released):
    refused = old.migrate("python", "-m", "app.migrate", check=False)
    assert "back it up, then run once with --adopt 2" in refused
    assert versions(old) == ""
    assert old.sql("SELECT to_regclass('folders') IS NULL") == "t"

    old.migrate("python", "-m", "app.migrate", "--adopt", str(released))
    assert versions(old) == "1,2,3,4"
    owner = "00000000-0000-4000-8000-000000000001"
    assert old.sql("SELECT id, original_name, size_bytes, owner_id, folder_id FROM files") == (
        f"{FILE}|old.txt|3|{owner}|"
    )
    uploads = [UPLOAD] if released == 2 else []
    assert old.sql("SELECT owner_id FROM uploads").splitlines() == [owner for _ in uploads]

    # The rest of the release runs on the upgraded database.
    old.up()
    assert [file["id"] for file in old.http.get("/api/files").json()] == [FILE]
    assert [upload["id"] for upload in old.http.get("/api/uploads").json()] == uploads


def test_running_again_changes_nothing(lab):
    before = lab.migrate(*STATUS)
    assert [line.split()[1] for line in before.splitlines()] == [
        "files", "uploads", "owners_and_folders", "listing_index",
    ]  # fmt: skip
    assert '"ran": []' in lab.migrate("python", "-m", "app.migrate")
    assert lab.migrate(*STATUS) == before


IN_PYTHON = """
import os, psycopg
from app.migrate import Migration, load, migrate
sql = "CREATE TABLE half_done (id int); SELECT 1 / 0;"
with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"], autocommit=True) as conn:
    try:
        migrate(conn, [*load(), Migration(len(load()) + 1, "broken", sql)])
    except psycopg.errors.DivisionByZero:
        print("failed as planned")
"""


def test_a_migration_that_fails_in_the_middle_leaves_nothing(lab):
    before = versions(lab)
    assert "failed as planned" in lab.migrate("python", "-c", IN_PYTHON)
    assert lab.sql("SELECT to_regclass('half_done') IS NULL") == "t"
    assert versions(lab) == before


def test_the_api_does_not_start_on_a_schema_it_does_not_know(lab):
    lab.sql("INSERT INTO schema_migrations VALUES (999, 'from_the_future', repeat('0', 64))")
    try:
        lab.compose("restart", "api")
        code = lab.docker("wait", lab.compose("ps", "--all", "--quiet", "api").strip())
        assert code != "0"
        assert "The database is newer than this code" in lab.compose("logs", "api")
    finally:
        lab.sql("DELETE FROM schema_migrations WHERE version = 999")
    lab.compose("start", "api")
    lab.wait_until_ready()


def test_the_api_knows_no_admin_password(lab):
    for service in ("api", "worker"):
        names = lab.compose("exec", "-T", service, "sh", "-c", "env | cut -d= -f1").split()
        assert "DATABASE_URL" in names
        assert not any("ADMIN" in name or "MIGRATE" in name for name in names)
