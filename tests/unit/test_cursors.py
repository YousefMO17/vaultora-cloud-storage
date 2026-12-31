"""Pages, cursors and the names of folders."""

import base64
import json

import pytest
from app.errors import InvalidCursor, InvalidName
from app.folders import check_name
from app.paging import decode_cursor, encode_cursor, make_page


def test_the_extra_row_becomes_a_cursor_and_not_a_result():
    page = make_page(["a", "b", "c"], 2, lambda row: [row])
    assert page.items == ["a", "b"]
    assert decode_cursor(page.next_cursor, 1) == ["b"]


@pytest.mark.parametrize("rows", [[], ["a"], ["a", "b"]])
def test_the_last_page_has_no_cursor(rows):
    page = make_page(rows, 2, lambda row: [row])
    assert (page.items, page.next_cursor) == (rows, None)


def test_a_cursor_survives_any_name():
    for name in ("ملاحظات", "a+b/c=d&e", "\U0001f4c1", "'; DROP TABLE files; --"):
        assert decode_cursor(encode_cursor([name]), 1) == [name]


def pack(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode()


@pytest.mark.parametrize(
    "cursor",
    ["x", "!!!", "ملف", pack("text"), pack([]), pack(["a", "b"]), pack([1]), pack(["\x00"]),
     pack(["\ud800"]), pack({"a": 1})],
)  # fmt: skip
def test_a_damaged_cursor_is_refused(cursor):
    with pytest.raises(InvalidCursor):
        decode_cursor(cursor, 1)


@pytest.mark.parametrize("name", ["", "  ", ".", "..", "a/b", "a\\b", "a\nb", "x" * 256])
def test_bad_names_are_refused(name):
    with pytest.raises(InvalidName):
        check_name(name)


def test_good_names_are_kept_and_trimmed():
    assert check_name("  Tax 2026 ") == "Tax 2026"
    assert check_name("صور") == "صور"
