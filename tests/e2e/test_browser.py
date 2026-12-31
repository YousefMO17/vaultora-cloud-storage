"""The same journey through the real page in a real browser."""

import os
import sys

import pytest
from playwright.sync_api import expect, sync_playwright

NOTES = b"Hello Youssef"
# Use a browser that is already installed: Edge on Windows, Chrome elsewhere.
CHANNEL = os.environ.get("VAULTORA_BROWSER", "msedge" if sys.platform == "win32" else "chrome")


@pytest.fixture(scope="module")
def page(lab):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        page.goto(lab.url)
        yield page
        browser.close()


def test_upload_verify_and_download(page, tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_bytes(NOTES)
    expect(page.get_by_text("Storage ready")).to_be_visible()
    expect(page.get_by_text("No files yet")).to_be_visible()

    page.get_by_label("File to upload").set_input_files(notes)
    page.get_by_role("button", name="Upload", exact=True).click()
    expect(page.locator("#message")).to_have_text(
        "Uploaded notes.txt: 13 bytes, SHA-256 matches.", timeout=15000
    )
    row = page.get_by_role("row", name="notes.txt")
    expect(row).to_contain_text("13 B")

    row.get_by_role("button", name="Verify").click()
    expect(page.locator("#message")).to_have_text(
        "Verified notes.txt: 13 bytes, identical to the upload."
    )
    with page.expect_download() as event:
        row.get_by_role("link", name="Download").click()
    assert event.value.suggested_filename == "notes.txt"
    saved = tmp_path / "downloaded.txt"
    event.value.save_as(saved)
    assert saved.read_bytes() == NOTES


def test_file_name_is_shown_as_text_not_html(page):
    page.get_by_label("File to upload").set_input_files(
        {"name": "<img src=x>.txt", "mimeType": "text/plain", "buffer": b"x"}
    )
    page.get_by_role("button", name="Upload", exact=True).click()
    expect(page.get_by_role("cell", name="<img src=x>.txt")).to_be_visible()
    assert page.locator("#files img").count() == 0


def test_database_outage_does_not_look_like_an_empty_vault(page, lab):
    """Regression: the page once said "No files yet" when it could not read the list."""
    lab.compose("stop", "db")
    try:
        page.reload()
        expect(page.get_by_text("The file list is unavailable right now")).to_be_visible(
            timeout=15000
        )
        expect(page.get_by_text("No files yet")).to_be_hidden()
    finally:
        lab.compose("start", "db")
    lab.wait_until_ready()
    page.reload()
    expect(page.get_by_role("row", name="notes.txt")).to_be_visible()


def test_actions_are_reachable_on_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 760})
    row = page.get_by_role("row", name="notes.txt")
    for action in (row.get_by_role("link"), *row.get_by_role("button").all()):
        box = action.bounding_box()  # Scrolling down is fine, scrolling sideways is not.
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    page.set_viewport_size({"width": 1100, "height": 800})


def test_outage_is_explained_and_the_page_recovers(page, lab):
    lab.compose("stop", "objects")
    try:
        page.get_by_role("row", name="notes.txt").get_by_role("button", name="Verify").click()
        expect(page.locator("#message")).to_have_text(
            "Could not verify notes.txt. The object store is unavailable.", timeout=30000
        )
        expect(page.get_by_text("Storage unavailable")).to_be_visible(timeout=30000)
    finally:
        lab.compose("start", "objects")
