"""History and trash in a real browser."""

import pytest
from playwright.sync_api import expect
from test_folders_page import page  # noqa: F401


@pytest.fixture
def report(lab, page):  # noqa: F811
    """A file with two versions, freshly named for each test."""

    def make(name):
        lab.upload(name, b"the good text")
        lab.upload(name, b"the bad text")
        page.reload()
        return page.get_by_role("row", name=name)

    return make


def upload(page, name, content):  # noqa: F811
    page.get_by_label("File to upload").set_input_files(
        {"name": name, "mimeType": "text/plain", "buffer": content}
    )
    page.get_by_role("button", name="Upload", exact=True).click()


def test_the_page_says_when_a_name_becomes_a_version(page, lab):  # noqa: F811
    upload(page, "again.txt", b"one")
    expect(page.locator("#message")).to_have_text("Uploaded again.txt: 3 bytes, SHA-256 matches.")
    upload(page, "again.txt", b"three")
    expect(page.locator("#message")).to_have_text(
        "Uploaded again.txt as version 2: 5 bytes, SHA-256 matches."
    )
    expect(page.get_by_role("row", name="again.txt")).to_have_count(1)


def test_an_old_version_can_be_downloaded_and_restored(page, lab, report):  # noqa: F811
    row = report("report.txt")
    row.get_by_role("button", name="Version 2", exact=True).click()
    expect(page.locator("#versions-rows li")).to_have_count(2)
    expect(page.locator("#versions-rows li").first).to_contain_text("Version 2 (current)")
    expect(page.get_by_role("button", name="Restore version 2")).to_have_count(0)

    with page.expect_download() as download:
        page.get_by_role("link", name="Download version 1").click()
    assert download.value.path().read_bytes() == b"the good text"

    page.get_by_role("button", name="Restore version 1").click()
    expect(page.locator("#message")).to_have_text(
        "report.txt has the content of version 1 again, as version 3."
    )
    row.get_by_role("button", name="Verify").click()
    expect(page.locator("#message")).to_have_text(
        "Verified report.txt: 13 bytes, identical to the upload."
    )
    row.get_by_role("button", name="Version 3", exact=True).click()
    expect(page.locator("#versions-rows li").first).to_contain_text("restored from version 1")


def test_delete_and_restore_with_a_name_that_is_taken(page, lab, report):  # noqa: F811
    report("todo.txt").get_by_role("button", name="Delete").click()
    expect(page.locator("#message")).to_have_text("Moved todo.txt to the trash.")
    expect(page.get_by_role("row", name="todo.txt")).to_have_count(0)
    lab.upload("todo.txt", b"a new one")

    page.get_by_role("button", name="Trash").click()
    page.get_by_role("button", name="Restore todo.txt").click()
    expect(page.locator("#name-title")).to_have_text("todo.txt exists there already. New name")
    page.get_by_label("Name", exact=True).fill("todo old.txt")
    page.get_by_role("button", name="Save").click()
    expect(page.locator("#message")).to_have_text("Restored todo old.txt to My files.")
    expect(page.get_by_role("row", name="todo old.txt")).to_be_visible()
    expect(page.get_by_role("row", name="todo.txt")).to_be_visible()


def test_deleting_forever_needs_a_clear_yes(page, lab, report):  # noqa: F811
    report("final.txt").get_by_role("button", name="Delete").click()
    expect(page.locator("#message")).to_have_text("Moved final.txt to the trash.")
    page.get_by_role("button", name="Trash").click()
    page.get_by_role("button", name="Delete final.txt forever").click()
    page.keyboard.press("Enter")  # The harmless button has the focus.
    expect(page.locator("#ask-dialog")).to_be_hidden()
    expect(page.locator("#trash-rows")).to_contain_text("final.txt")

    page.get_by_role("button", name="Delete final.txt forever").click()
    page.get_by_role("button", name="Delete forever", exact=True).click()
    expect(page.locator("#message")).to_have_text("Deleted final.txt for good.")
    page.get_by_role("button", name="Trash").click()
    expect(page.locator("#trash-rows")).not_to_contain_text("final.txt")
