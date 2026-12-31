"""Names of copies: readable, harmless and never too long."""

from uuid import uuid4

import pytest
from app.metadata import Base, conflict_name


@pytest.mark.parametrize(
    ("name", "device", "number", "wanted"),
    [
        ("notes.txt", "laptop", 1, "notes (conflict from laptop).txt"),
        ("notes.txt", "laptop", 3, "notes (conflict from laptop 3).txt"),
        ("notes.txt", "", 1, "notes (conflict).txt"),
        ("notes.txt", "", 2, "notes (conflict 2).txt"),
        ("archive.tar.gz", "pc", 1, "archive.tar (conflict from pc).gz"),
        ("README", "pc", 1, "README (conflict from pc)"),
        (".profile", "pc", 1, ".profile (conflict from pc)"),
        ("Hello. This is a long sentence", "pc", 1,
         "Hello. This is a long sentence (conflict from pc)"),
        ("a.txt", "../../<x>\\\n", 1, "a (conflict from x).txt"),
        ("a.txt", "لابتوب يوسف", 1, "a (conflict from لابتوب يوسف).txt"),
    ],
)  # fmt: skip
def test_conflict_name(name, device, number, wanted):
    assert conflict_name(name, device, number) == wanted


def test_a_long_name_keeps_its_ending_and_its_note():
    made = conflict_name("x" * 251 + ".txt", "d" * 100, 12)
    assert len(made) == 255
    assert made.endswith(f" (conflict from {'d' * 40} 12).txt")


def test_base():
    file_id = uuid4()
    assert Base.parse(None) is None
    assert Base.parse("new") == Base(None, 0)
    assert Base.parse(f"{file_id}:12") == Base(file_id, 12)
