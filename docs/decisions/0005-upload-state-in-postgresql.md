# 5. Keep upload state in PostgreSQL

Date: 2026-12-31. Status: accepted.

## Context

To continue an upload, the server must know which parts arrived. It must also decide what happens when a cancellation, a late part and a completion meet.

## Options

1. **Ask the object store** with `ListParts`. No second copy of the truth. It knows sizes and ETags, but not the file name, the declared size, our SHA-256 or whether a user cancelled.
2. **A status column in `files`.** One table. Every query that lists files must then remember to filter out unfinished ones, and the API needs the right to change finished rows.
3. **Separate `uploads` and `upload_parts` tables.** Unfinished work cannot leak into the file list. Two more tables.
4. **Redis.** Fast, and it forgets by itself. It is one more service, and by default it can lose the last second of writes.

## Decision

Option 3, with six named states. Every change of state is one `UPDATE ... WHERE status = ...`, so the database decides who came first.

## Consequences

- `files` still has no update right. A finished file cannot be changed through the API's role.
- Adding the file and closing the upload share one transaction. There is no moment when both or neither are true.
- The parts exist in two places. The object store is asked for its own list when it joins them, and the result is checked against the recorded hashes.
- Closed uploads leave a row behind.

Revisit if part rows become a measurable load: 256 inserts for a 2 GiB file are not.
