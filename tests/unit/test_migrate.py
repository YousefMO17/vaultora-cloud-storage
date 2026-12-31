"""Which migrations run, and when the runner refuses, without a database."""

import pytest
from app.errors import SchemaMismatch
from app.migrate import FOLDER, load, pending


@pytest.fixture
def files(tmp_path):
    for number, name in enumerate(("one", "two", "three"), start=1):
        (tmp_path / f"{number:04}_{name}.sql").write_text(f"SELECT {number};\n")
    return load(tmp_path)


def history(files):
    return {migration.version: migration.sha256 for migration in files}


def test_the_released_files_are_numbered_without_gaps():
    assert [migration.version for migration in load(FOLDER)][:4] == [1, 2, 3, 4]


def test_a_gap_is_refused(tmp_path):
    (tmp_path / "0001_one.sql").write_text("SELECT 1;")
    (tmp_path / "0003_three.sql").write_text("SELECT 3;")
    with pytest.raises(SchemaMismatch, match="without gaps"):
        load(tmp_path)


def test_only_what_has_not_run_is_pending(files):
    assert pending(files, {}) == files
    assert pending(files, history(files[:2])) == files[2:]
    assert pending(files, history(files)) == []


def test_an_edited_migration_is_refused(files):
    with pytest.raises(SchemaMismatch, match="Migration 2 was edited"):
        pending(files, history(files) | {2: "0" * 64})


def test_old_code_refuses_a_newer_database(files):
    with pytest.raises(SchemaMismatch, match="newer than this code"):
        pending(files[:2], history(files))


def test_windows_line_endings_do_not_change_the_hash(tmp_path):
    (tmp_path / "0001_one.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    windows = load(tmp_path)[0].sha256
    (tmp_path / "0001_one.sql").write_bytes(b"SELECT 1;\nSELECT 2;\n")
    assert load(tmp_path)[0].sha256 == windows
