"""Folders, moving, paging and owners in a real browser."""

import pytest
from playwright.sync_api import expect, sync_playwright
from test_browser import CHANNEL


@pytest.fixture
def page(lab):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        page.goto(lab.url)
        yield page
        browser.close()


def create(page, name):
    page.get_by_role("button", name="New folder").click()
    page.get_by_label("Name", exact=True).fill(name)
    page.get_by_role("button", name="Save").click()


def test_create_open_upload_move_and_go_back(page, lab):
    create(page, "School")
    expect(page.locator("#message")).to_have_text("Created the folder School.")
    page.get_by_role("button", name="Open folder School").click()
    expect(page.locator("#upload-target")).to_have_text("School")
    expect(page.get_by_text("No files yet")).to_be_visible()

    page.get_by_label("File to upload").set_input_files(
        {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"Hello Youssef"}
    )
    page.get_by_role("button", name="Upload", exact=True).click()
    row = page.get_by_role("row", name="notes.txt")
    expect(row).to_be_visible()

    page.reload()  # The address remembers the folder.
    expect(row).to_be_visible()

    row.get_by_role("button", name="Rename").click()
    page.get_by_label("Name", exact=True).fill("lesson.txt")
    page.keyboard.press("Enter")
    expect(page.get_by_role("row", name="lesson.txt")).to_be_visible()

    page.get_by_role("row", name="lesson.txt").get_by_role("button", name="Move").click()
    expect(page.locator("#move-place")).to_have_text("My files")
    page.get_by_role("button", name="Move here").click()
    expect(page.locator("#message")).to_have_text("Moved lesson.txt to My files.")
    expect(page.get_by_text("No files yet")).to_be_visible()

    page.go_back()
    expect(page.locator("#upload-target")).to_have_text("My files")
    expect(page.get_by_role("row", name="lesson.txt")).to_be_visible()


def test_cancelling_a_dialog_changes_nothing(page):
    page.get_by_role("button", name="New folder").click()
    page.get_by_label("Name", exact=True).fill("Never")
    page.get_by_role("button", name="Cancel").click()
    page.get_by_role("button", name="New folder").click()
    page.get_by_label("Name", exact=True).fill("Never")
    page.keyboard.press("Escape")
    page.reload()
    expect(page.get_by_text("Storage ready")).to_be_visible()
    expect(page.get_by_text("Never")).to_have_count(0)


def test_a_full_folder_explains_why_it_stays(page, lab):
    folder = lab.new_folder("Full")
    lab.upload("inside.txt", b"x", folder["id"])
    page.reload()
    page.get_by_role("row", name="Open folder Full").get_by_role("button", name="Delete").click()
    expect(page.locator("#message")).to_have_text("The folder is not empty.")
    expect(page.get_by_role("row", name="Open folder Full")).to_be_visible()


def test_show_more_adds_the_next_page(page, lab):
    folder = lab.new_folder("Crowded")["id"]
    lab.sql(
        f"""
        INSERT INTO files (id, owner_id, folder_id, original_name, object_key, size_bytes, sha256,
                           content_type)
        SELECT gen_random_uuid(), '00000000-0000-4000-8000-000000000001', '{folder}', 'file ' || n,
               'synthetic/' || n, 1, repeat('0', 64), 'text/plain'
        FROM generate_series(1, 130) AS n
        """
    )
    page.goto(f"{lab.url}/#folder={folder}")
    expect(page.locator("#file-rows tr")).to_have_count(100)
    page.get_by_role("button", name="Show more files").click()
    expect(page.locator("#file-rows tr")).to_have_count(130)
    expect(page.get_by_role("button", name="Show more files")).to_be_hidden()


def test_owners_have_separate_files(page, lab):
    lab.upload("mine.txt", b"x")
    page.reload()
    expect(page.get_by_role("row", name="mine.txt")).to_be_visible()
    page.get_by_label("Owner").select_option("guest")
    expect(page.get_by_text("No files yet")).to_be_visible()
    expect(page.get_by_label("Owner")).to_have_value("guest")
    expect(page.get_by_text("mine.txt")).to_have_count(0)


def test_an_unknown_folder_is_not_shown_as_empty(page, lab):
    page.goto(f"{lab.url}/#folder=11111111-1111-4111-8111-111111111111")
    expect(page.get_by_text("This folder does not exist.")).to_be_visible()
    expect(page.get_by_text("No files yet")).to_be_hidden()
