# 8. Folders are rows that point to their parent

Date: 2026-12-31. Status: accepted.

## Context

Users expect folders inside folders, and they expect renaming and moving to be instant.

## Options

1. **Put the path into the object key**, such as `School/Maths/notes.txt`. S3 has no rename: moving a folder copies and deletes every object below it, and a crash in the middle leaves half of it.
2. **Store the whole path as text in every row.** Listing is easy. Renaming one folder rewrites every row below it.
3. **Each folder stores its parent.** Moving changes one row. Finding the full path needs one step per level.
4. **A closure table** with one row for every pair of ancestor and descendant. Fast for whole subtrees. A move rewrites many pairs.

## Decision

Option 3. A recursive query builds the path. Object keys stay `files/<id>` forever.

## Consequences

- Renaming and moving never touch the object store.
- "A folder may not move below itself" is not something a foreign key can say. The API checks the path of the target, and one lock per owner makes sure that two moves cannot pass this check at the same time.
- Sibling folders have different names. Files may share a name, as before, until milestone 04 decides what a second `notes.txt` means.
- Only empty folders can be deleted. The foreign keys enforce it. Deleting a whole tree needs a way back first, and that is milestone 04.

Revisit if a feature needs the total size or a search of a whole subtree on every page view.

Update, milestone 04: file names are unique in their folder now ([decision 11](0011-versions-are-rows.md)), and a folder with content can be deleted into the trash ([decision 12](0012-delete-in-two-steps.md)).
