"""The page notices what another device does."""

from playwright.sync_api import expect
from test_folders_page import page  # noqa: F401


def test_a_change_from_elsewhere_appears_without_a_reload(page, lab):  # noqa: F811
    expect(page.locator("#health")).to_have_text("Storage ready")
    file = lab.upload("from-elsewhere.txt", b"hello").json()
    row = page.get_by_role("row", name="from-elsewhere.txt")
    expect(row).to_be_visible(timeout=10_000)
    lab.http.delete(f"/api/files/{file['id']}")
    expect(row).to_have_count(0, timeout=10_000)


def test_an_open_dialog_is_not_disturbed(page, lab):  # noqa: F811
    page.get_by_role("button", name="New folder").click()
    page.get_by_label("Name", exact=True).fill("half typed")
    with page.expect_response(lambda r: "/api/changes" in r.url and r.json()["items"]):
        lab.upload("meanwhile.txt", b"x")
    expect(page.get_by_label("Name", exact=True)).to_have_value("half typed")
    expect(page.get_by_role("row", name="meanwhile.txt")).to_have_count(0)
    page.get_by_role("button", name="Cancel").first.click()
    expect(page.get_by_role("row", name="meanwhile.txt")).to_be_visible(timeout=10_000)
