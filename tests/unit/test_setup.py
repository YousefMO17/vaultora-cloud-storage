"""Settings, secrets generation and the shared fixture file."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import init_env
import make_fixture
import pytest
from app.config import load_settings

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = (ROOT / ".env.example").read_text("utf-8")

COMPLETE = {
    "DATABASE_URL": "postgresql://x",
    "S3_ENDPOINT": "http://x",
    "S3_ACCESS_KEY": "a",
    "S3_SECRET_KEY": "b",
    "S3_BUCKET": "c",
}


def test_settings_name_every_missing_variable():
    with pytest.raises(RuntimeError, match="S3_ENDPOINT, S3_BUCKET"):
        load_settings(COMPLETE | {"S3_ENDPOINT": "", "S3_BUCKET": ""})


@pytest.mark.parametrize("value", ["0", "-1"])
@pytest.mark.parametrize("name", ["MAX_UPLOAD_BYTES", "MAX_PARALLEL_UPLOADS"])
def test_settings_reject_useless_limits(name, value):
    with pytest.raises(RuntimeError, match=name):
        load_settings(COMPLETE | {name: value})


def test_init_replaces_every_placeholder_and_keeps_an_existing_env(tmp_path):
    example = (ROOT / ".env.example").read_text("utf-8")
    (tmp_path / ".env.example").write_text(example, encoding="utf-8")
    init_env.main(tmp_path)
    created = (tmp_path / ".env").read_text("utf-8")
    assert "=CHANGE_ME" not in created

    init_env.main(tmp_path)
    assert (tmp_path / ".env").read_text("utf-8") == created


def test_fixture_is_exactly_the_documented_bytes(tmp_path):
    make_fixture.main(tmp_path)
    assert (tmp_path / "fixtures" / "notes.txt").read_bytes() == b"Hello Youssef"
    big = (tmp_path / "fixtures" / "big.bin").read_bytes()
    assert len(big) == 33 * 1024 * 1024
    assert (big[:1], big[8 * 1024 * 1024 :][:1], big[-1:]) == (b"A", b"B", b"E")


def test_powershell_helper_passes_a_single_argument_whole(tmp_path):
    """Regression: `init` once ran `python s` instead of `python scripts/init_env.py`."""
    shell = "powershell" if sys.platform == "win32" else "pwsh"
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    shutil.copy(ROOT / ".env.example", tmp_path)
    helper = str(tmp_path / "scripts" / "vaultora.ps1")
    command = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", helper, "init"]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / ".env").exists()


def test_every_service_with_our_image_can_build_it():
    """Regression: a clean machine tried to download the worker's image and failed."""
    result = subprocess.run(
        ["docker", "compose", "config", "--format", "json"],
        cwd=ROOT,
        env=os.environ
        | {name: "x" for name in re.findall(r"^(\w+)=CHANGE_ME", EXAMPLE, flags=re.MULTILINE)},
        capture_output=True,
        text=True,
        check=True,
    )
    services = json.loads(result.stdout)["services"]
    ours = [s for s in services.values() if s["image"].startswith("vaultora-api")]
    assert len(ours) == 2
    assert all("build" in service for service in ours)
