# 10. Continue a list from a row, not from a number

Date: 2026-12-31. Status: accepted.

## Context

The list showed the 100 newest files, and older ones could not be reached at all.

## Options

1. **`LIMIT 100 OFFSET 100`.** Page numbers for free. The database reads and throws away everything before the page. A file added between two requests pushes the last row of page one onto page two.
2. **A cursor:** "continue after this creation time and id". The index jumps to that place. There is no page number and no total.

## Decision

Option 2. The cursor travels in the `X-Next-Cursor` header. The body stays a plain list, so a client written for version 0.1 still works and sees the first page.

The query is served by one index on `(owner_id, folder_id, created_at DESC, id DESC)`: first the columns compared with `=`, then the sort order. The id is part of the order because two files can share a creation time.

The query sorts by `folder_id` first, although every row of one page has the same `folder_id`. Without it PostgreSQL does not see that the index already has the right order when the condition is `folder_id IS NULL`, which is how the top level is stored. The folder list does the same with `parent_id`. See [journal 14](../engineering-journal.md).

## Consequences

- On 200,000 rows the first page reads 105 blocks instead of 5,092. Page 19 costs the same as page 1, while `OFFSET 1800` read 1,922 blocks. See the [evidence](../evidence/milestone-03.md#the-listing-query-before-and-after-its-index).
- The index took 15 MB next to a table of 39 MB, and every new file writes to it.
- The page offers "Show more", not page numbers.
- The cursor is readable by anyone who decodes it. It holds a time and an id from the list itself, and the owner is never taken from it.
