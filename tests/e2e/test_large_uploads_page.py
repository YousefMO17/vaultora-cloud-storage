"""Pause, reload, resume and cancel in a real browser."""

import os

import pytest
from lab import PART, sha
from playwright.sync_api import expect, sync_playwright
from test_browser import CHANNEL

SIZE = PART * 3 + 1000


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path = tmp_path_factory.mktemp("big") / "video.bin"
    path.write_bytes(os.urandom(SIZE))
    return path


@pytest.fixture
def page(lab):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        page.goto(lab.url)
        yield page
        browser.close()


def choose_and_send(page, path):
    page.get_by_label("File to upload").set_input_files(path)
    page.get_by_role("button", name="Upload", exact=True).click()


def stop_after_two_parts(page, path):
    """Parts 3 and 4 never reach the server, as if the network went silent."""
    held = []
    page.route("**/parts/3", held.append)
    page.route("**/parts/4", held.append)
    choose_and_send(page, path)
    expect(page.locator("#progress-text")).to_have_text("10.0 MiB of 15.0 MiB stored")
    page.get_by_role("button", name="Pause").click()
    expect(page.locator("#message")).to_have_text("Paused video.bin. Stored parts are kept.")
    # Drop the held requests. Removing the routes alone would let them through.
    for route in held:
        route.abort()
    page.unroute_all()


def resume_with(page, path):
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Resume").click()
    chooser.value.set_files(path)


def test_resume_after_a_reload_sends_only_the_missing_parts(page, lab, video):
    stop_after_two_parts(page, video)
    page.reload()
    expect(page.get_by_text("2 of 4 parts stored")).to_be_visible()

    sent = []
    page.on("request", lambda r: sent.append(r.url[-1]) if r.method == "PUT" else None)
    resume_with(page, video)
    expect(page.locator("#message")).to_have_text(
        f"Uploaded video.bin: 4 parts verified, 2 already stored, {PART + 1000} bytes sent now.",
        timeout=15000,
    )
    assert sorted(sent) == ["3", "4"]
    stored = lab.http.get("/api/files").json()[0]
    assert stored["sha256"] == sha(video.read_bytes())
    key = lab.key_of(stored["id"])
    received = f"SELECT bytes_received FROM uploads WHERE 'files/' || id = '{key}'"
    assert lab.sql(received) == str(SIZE)
    expect(page.get_by_text("Unfinished uploads")).to_be_hidden()


def test_a_different_file_cannot_continue_an_upload_and_cancel_cleans_up(
    page, lab, video, tmp_path
):
    stop_after_two_parts(page, video)
    other = tmp_path / "video.bin"
    other.write_bytes(os.urandom(SIZE))
    resume_with(page, other)
    expect(page.locator("#message")).to_have_text(
        "Upload failed. This is not the same file as video.bin. Nothing was sent."
    )
    page.get_by_role("button", name="Cancel upload").click()
    expect(page.locator("#message")).to_have_text(
        "Cancelled video.bin. Its stored parts were removed."
    )
    expect(page.get_by_text("Unfinished uploads")).to_be_hidden()
    assert lab.unfinished_storage() == {}


def test_a_short_network_failure_repairs_itself(page, lab, video):
    failures = []

    def fail_once(route):
        if failures:
            route.continue_()
        else:
            failures.append(route.request.url)
            route.abort()

    page.route("**/parts/2", fail_once)
    choose_and_send(page, video)
    expect(page.locator("#message")).to_contain_text("4 parts verified", timeout=15000)
    assert len(failures) == 1


def test_an_upload_can_continue_after_the_server_disappears(page, lab, video):
    """Regression: the row kept saying "sending now" and Resume stayed disabled."""
    gone = []

    def vanish(route):
        if route.request.url.endswith("/parts/3"):
            gone.append(True)
        route.abort() if gone else route.continue_()

    page.route("**/api/**", vanish)
    choose_and_send(page, video)
    expect(page.locator("#message")).to_have_text(
        "Upload failed. The server cannot be reached.", timeout=30000
    )
    expect(page.get_by_text("waiting for the server")).to_be_visible()

    page.unroute_all()
    resume_with(page, video)
    expect(page.locator("#message")).to_contain_text("4 parts verified", timeout=15000)
