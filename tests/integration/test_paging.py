"""Pages of long lists, and the index that keeps them fast."""

import json

import pytest
from app import folders
from app import metadata as files

ROWS = 20_000
FOLDERS = 20


@pytest.fixture(scope="module")
def crowded(lab):
    """Rows only, no objects: these tests are about the database."""
    ids = [lab.new_folder(f"folder {n:02}")["id"] for n in range(FOLDERS)]
    values = ", ".join(f"({n}, '{folder}'::uuid)" for n, folder in enumerate(ids))
    # Seven files share each moment, so the order needs more than the time.
    lab.sql(
        f"""
        INSERT INTO files (id, owner_id, folder_id, original_name, object_key, size_bytes, sha256,
                           content_type, created_at)
        SELECT gen_random_uuid(), '00000000-0000-4000-8000-000000000001', f.id, 'file ' || n,
               'synthetic/' || n, 1, repeat('0', 64), 'text/plain',
               timestamptz '2026-01-01' + n / 7 * interval '1 second'
        FROM generate_series(1, {ROWS}) AS n JOIN (VALUES {values}) AS f (place, id)
          ON f.place = n % {FOLDERS}
        """
    )
    lab.sql("ANALYZE files")
    return ids


def walk(lab, kind, **where):
    """Follow the cursors from the first page to the last."""
    cursor, found, pages = None, [], 0
    while pages == 0 or cursor:
        answer = lab.http.get(f"/api/{kind}", params=where | ({"cursor": cursor} if cursor else {}))
        assert answer.status_code == 200, answer.text
        found += answer.json()
        pages += 1
        cursor = answer.headers.get("X-Next-Cursor")
    return found, pages


def test_walking_the_pages_returns_every_file_once_in_order(lab, crowded):
    found, pages = walk(lab, "files", folder_id=crowded[3], limit=150)
    expected = lab.sql(
        f"SELECT id FROM files WHERE folder_id = '{crowded[3]}' ORDER BY created_at DESC, id DESC"
    ).splitlines()
    assert [file["id"] for file in found] == expected
    assert (len(found), pages) == (ROWS // FOLDERS, 7)


def test_a_file_added_while_paging_shifts_nothing(lab, crowded):
    """With OFFSET, the last file of page one would appear again on page two."""
    where = {"folder_id": crowded[4], "limit": 10}
    first = lab.http.get("/api/files", params=where)
    lab.upload("newest.txt", b"x", crowded[4])
    second = lab.http.get(
        "/api/files", params=where | {"cursor": first.headers["X-Next-Cursor"]}
    ).json()
    assert not {file["id"] for file in first.json()} & {file["id"] for file in second}


def test_folders_are_paged_by_name(lab, crowded):
    found, pages = walk(lab, "folders", limit=6)
    assert [folder["name"] for folder in found] == [f"folder {n:02}" for n in range(FOLDERS)]
    assert pages == 4


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "limit=x"])
def test_a_page_size_has_limits(lab, query):
    assert lab.http.get(f"/api/files?{query}").status_code == 422


@pytest.mark.parametrize("cursor", ["broken", "WyJhIiwgImIiXQ"])
def test_a_wrong_cursor_is_explained(lab, cursor):
    answer = lab.http.get("/api/files", params={"cursor": cursor})
    assert answer.status_code == 400
    assert answer.json()["error"]["code"] == "invalid_cursor"


def plan(lab, query, **values):
    """The plan of a query the API really runs, and how many rows it had to look at."""
    owner = "'00000000-0000-4000-8000-000000000001'"
    text = lab.sql(
        "EXPLAIN (ANALYZE, FORMAT JSON) " + query % ({"owner": owner, "limit": 101} | values)
    )
    nodes, waiting = [], [json.loads(text)[0]["Plan"]]
    while waiting:
        node = waiting.pop()
        nodes.append(node)
        waiting += node.get("Plans", [])
    touched = sum(
        (node["Actual Rows"] + node.get("Rows Removed by Filter", 0)) * node["Actual Loops"]
        for node in nodes
        if "Relation Name" in node
    )
    return {node["Node Type"] for node in nodes}, touched


def test_the_index_reads_one_page_instead_of_the_whole_table(lab, crowded):
    query, folder = files.listing(crowded[5], False), f"'{crowded[5]}'"
    used, touched = plan(lab, query, value=folder)
    assert "Index Scan" in used
    assert "Sort" not in used
    assert touched == 101

    lab.sql("DROP INDEX files_newest_in_folder")
    try:
        used, touched = plan(lab, query, value=folder)
    finally:
        lab.sql(
            "CREATE INDEX files_newest_in_folder"
            " ON files (owner_id, folder_id, created_at DESC, id DESC)"
        )
    assert "Seq Scan" in used
    assert touched >= ROWS


def test_a_crowded_top_level_is_read_through_the_index_too(lab, crowded):
    """The top level is NULL, not a value, and PostgreSQL plans that differently."""
    lab.sql(f"UPDATE files SET folder_id = NULL WHERE folder_id <> '{crowded[3]}'")
    lab.sql(
        "INSERT INTO folders (id, owner_id, name) SELECT gen_random_uuid(),"
        " '00000000-0000-4000-8000-000000000001', 'many ' || n FROM generate_series(1, 5000) AS n"
    )
    lab.sql("VACUUM ANALYZE files, folders")
    cursor = {"at": "'2026-01-01 00:20'", "id": "'80000000-0000-4000-8000-000000000001'"}
    for query, values in (
        (files.listing(None, False), {}),
        (files.listing(None, True), cursor),
        (folders.listing(None), {"after": "'many'"}),
    ):
        used, touched = plan(lab, query, **values)
        assert "Sort" not in used, query
        assert touched == 101, query
