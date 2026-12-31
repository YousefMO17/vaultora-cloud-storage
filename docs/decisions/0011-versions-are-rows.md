# 11. A version is a row, and bytes are never overwritten

Date: 2026-12-31. Status: accepted.

## Context

Uploading `notes.txt` twice created two files with the same name. People expect the second one to replace the first, and they expect a way back.

## Options

1. **Overwrite the object.** Simple, and the old bytes are gone. A crash in the middle leaves a row that describes other bytes.
2. **Turn on versioning in the object store.** S3 keeps old bytes under one key. The database would then have to follow the store's version ids, and a restore, a rename or a retention rule would need both systems to agree. Not every S3-compatible store behaves the same here.
3. **A new object for every upload, and a row per version in PostgreSQL.** The file row points to its current version.

## Decision

Option 3. `files` holds the name and the place, `versions` holds key, size and hash. A second upload with the same name in the same folder becomes the next version. A restore adds a new version that points to the old bytes.

One SQL statement decides between "new file" and "next version": `INSERT … ON CONFLICT … DO UPDATE`. Looking first and writing second would let two uploads both decide "new file".

## Consequences

- A restore writes one row and copies nothing, whatever the size of the file. It can itself be undone.
- Two people who save the same name at the same moment both end up in the history. Neither is told about the other. That is the subject of milestone 06.
- Every version costs its full size. A one-byte change in a 1 GiB file stores another 1 GiB.
- A list needs a second lookup per file to read size and hash: 509 blocks instead of 105 for 101 files. See the [evidence](../evidence/milestone-04.md#what-versions-cost-when-reading).
- Files with equal names from earlier releases are not merged. We cannot know whether they belong together, so the newest keeps the name and the others get a part of their id added.
