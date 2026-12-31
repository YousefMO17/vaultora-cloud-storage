# 12. Deleting hides first and removes later

Date: 2026-12-31. Status: accepted.

## Context

Until now nothing could be deleted, because there was no way back from a mistake.

## Options

1. **Delete at once and ask "are you sure?"** People learn to click yes.
2. **Move deleted rows into other tables.** The normal tables stay small. Every restore copies rows back, and every new column has to be added twice.
3. **A time in the same row.** `deleted_at` hides a file from lists. Everything else stays where it is.

## Decision

Option 3. A deleted file leaves its folder, so the folder can be deleted too. The row remembers the old folder and the names on the way to it. A restore uses that folder if it still exists, wherever it has moved, and otherwise creates the path again.

A folder with content can be deleted after a question. All files below it go to the trash, the folders are removed.

## Consequences

- Every query for normal files must say `deleted_at IS NULL`. A forgotten condition would show deleted files, so tests ask every route for one.
- The name of a deleted file is free again. If it was taken in the meantime, the restore is refused and the page asks for another name.
- Empty folders inside a deleted folder do not come back. Only files are remembered.
- "Delete forever" exists in the trash only, and it asks first, because it cannot be undone.
- The application's database role may now delete rows of `files` and `versions`. Before, it could not. It still cannot change a size, a hash or a key.
