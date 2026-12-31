# 13. The worker removes old bytes, and notes them first

Date: 2026-12-31. Status: accepted.

## Context

Old versions and the trash grow for ever unless something removes them. That touches two stores, and no transaction covers both.

## Options

1. **Delete the object, then the row.** After a crash in between, a listed version has no bytes.
2. **Delete the row, then the object.** After a crash in between, the object is an orphan and nobody remembers it.
3. **Delete the row and write a note in the same transaction.** Another step reads the notes and deletes the objects. This is often called an outbox.

## Decision

Option 3, with the table `object_deletions`. Versions leave 30 days after they were replaced, files 30 days after they were deleted. Both limits are settings.

A key is noted only if no other version uses it, because a restored version shares its bytes with the original. Directly before deleting an object, the worker asks once more.

## Consequences

- A crash or an outage of the object store delays a deletion. It never loses one.
- The current version is never old, no matter how long ago it was written.
- Retention locks a file before it removes versions, and so does a restore. The two cannot work on the same file at once. A locked file is skipped until the next round.
- One round removes at most 5,000 versions, files and objects each. The rest waits a minute, so that the worker's health check stays meaningful.
- "Deleted forever" becomes true within about a minute, not at once. Copies in backups stay.
