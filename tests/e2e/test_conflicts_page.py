"""The page shows both versions of a conflict and lets the user choose."""

import pytest
from playwright.sync_api import expect
from test_folders_page import page  # noqa: F401
from test_versions_page import upload


def put(lab, name, content, base, device=""):
    query = {"base": base, "device": device}
    return lab.http.post(
        "/api/files", files={"file": (name, content, "text/plain")}, params=query
    ).json()


@pytest.fixture
def conflict(lab, page):  # noqa: F811
    """One freshly named file with two edits of version 1, opened for comparison."""

    def make(name, first=b"title\nfrom the desktop\n", late=b"title\nfrom the laptop\n"):
        base = put(lab, name, b"title\n", "new")
        put(lab, name, first, f"{base['id']}:1", "desktop")
        copy = put(lab, name, late, f"{base['id']}:1", "laptop")
        page.reload()
        page.get_by_role("button", name=f"Compare the versions of {name}").click()
        return base["id"], copy

    return make


def test_the_page_never_replaces_what_it_has_not_shown(page, lab):  # noqa: F811
    page.route("**/api/changes*", lambda route: route.abort())  # The page hears nothing new.
    upload(page, "both.txt", b"mine, first")
    expect(page.locator("#message")).to_contain_text("Uploaded both.txt")
    file = next(f for f in lab.http.get("/api/files").json() if f["original_name"] == "both.txt")
    put(lab, "both.txt", b"from the laptop", f"{file['id']}:1", "laptop")
    page.evaluate("document.getElementById('message').textContent = ''")
    upload(page, "both.txt", b"mine, second")
    expect(page.locator("#message")).to_have_text(
        "Vaultora has a both.txt that this page had not shown. Nothing was replaced: "
        'yours is kept as "both (conflict from browser).txt". Please choose below.'
    )
    expect(page.locator("#conflict-rows li")).to_contain_text("also changed on browser")
    assert lab.http.get(f"/api/files/{file['id']}/content").content == b"from the laptop"


def test_both_sides_are_shown_and_the_differences_marked(page, conflict):  # noqa: F811
    conflict("look.txt")
    expect(page.locator("#conflict-title")).to_have_text("Two versions of look.txt")
    expect(page.locator("#conflict-text")).to_have_text(
        "Both were made from version 1. The second one was sent by laptop."
    )
    expect(page.locator("#original-text mark")).to_have_text("from the desktop\n")
    expect(page.locator("#other-text mark")).to_have_text("from the laptop\n")
    expect(page.locator("#original-text")).to_contain_text("title")
    # Both buttons look the same. A screen reader must be able to tell them apart.
    for name in ("look.txt", "look (conflict from laptop).txt"):
        button = page.get_by_role("button", name=f"Keep this one {name}", exact=True)
        expect(button).to_be_visible()
    page.get_by_role("button", name="Decide later").click()
    expect(page.get_by_role("button", name="Compare the versions of look.txt")).to_be_visible()


@pytest.mark.parametrize(
    ("press", "message", "content", "copy_stays"),
    [
        ("keep-original", "Kept {} as it is.", b"title\nfrom the desktop\n", False),
        ("keep-other", "{} has the other content now, as", b"title\nfrom the laptop\n", False),
        ("keep-both", "Kept both: {} and", b"title\nfrom the desktop\n", True),
    ],
)
def test_each_choice(page, lab, conflict, press, message, content, copy_stays):  # noqa: F811
    name = f"{press}.txt"
    file_id, copy = conflict(name)
    page.locator(f"#{press}").click()
    expect(page.locator("#message")).to_contain_text(message.format(name))
    expect(page.get_by_role("button", name=f"Compare the versions of {name}")).to_have_count(0)
    assert lab.http.get(f"/api/files/{file_id}/content").content == content
    row = page.get_by_role("row", name=copy["original_name"])
    expect(row).to_have_count(1 if copy_stays else 0)


def test_a_decision_about_an_old_view_is_refused(page, lab, conflict):  # noqa: F811
    file_id, _ = conflict("moving.txt")
    put(lab, "moving.txt", b"a third edit", f"{file_id}:2")
    page.locator("#keep-other").click()
    expect(page.locator("#message")).to_have_text(
        "One of the files has changed since. Look at it again."
    )
    assert lab.http.get(f"/api/files/{file_id}/content").content == b"a third edit"
    expect(page.get_by_role("button", name="Compare the versions of moving.txt")).to_be_visible()


def test_content_is_shown_as_text_and_binary_is_not_shown(page, conflict):  # noqa: F811
    conflict("odd.txt", b"<img src=x onerror=alert(1)>", b"\xff\x00\x01")
    expect(page.locator("#original-text")).to_have_text("<img src=x onerror=alert(1)>\n")
    expect(page.locator("#original-text img")).to_have_count(0)
    expect(page.locator("#other-text")).to_contain_text("No preview")


def test_a_delete_button_does_not_delete_what_it_has_not_shown(page, lab):  # noqa: F811
    page.route("**/api/changes*", lambda route: route.abort())
    file = put(lab, "stale.txt", b"one", "new")
    page.reload()
    row = page.get_by_role("row", name="stale.txt")
    expect(row).to_be_visible()
    put(lab, "stale.txt", b"two", f"{file['id']}:1")
    row.get_by_role("button", name="Delete").click()
    expect(page.locator("#message")).to_have_text(
        "This file is at version 2 now. It was not deleted."
    )


def test_a_name_in_the_previous_folder_does_not_count(page, lab):  # noqa: F811
    """The user opens a folder and uploads before its list has arrived."""
    outside = put(lab, "report.txt", b"outside", "new")
    folder = lab.new_folder("Slow list")
    page.reload()
    expect(page.get_by_role("row", name="report.txt")).to_be_visible()
    held = []
    page.route(
        f"**/api/files?folder_id={folder['id']}*",
        lambda route: held.append(route) if route.request.method == "GET" else route.continue_(),
    )
    page.get_by_role("button", name="Open folder Slow list").click()
    upload(page, "report.txt", b"inside")
    expect(page.locator("#message")).to_have_text("Uploaded report.txt: 6 bytes, SHA-256 matches.")
    assert lab.http.get(f"/api/files/{outside['id']}/content").content == b"outside"
    inside = lab.http.get("/api/files", params={"folder_id": folder["id"]}).json()
    assert [file["version"] for file in inside] == [1]
    for route in held:
        route.continue_()
