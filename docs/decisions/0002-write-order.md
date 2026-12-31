# 2. Write bytes first, then metadata

Date: 2026-12-31. Status: accepted.

## Context

One upload needs two writes to two systems that do not share a transaction. A failure between them leaves one without the other.

## Options

1. **Row, then object.** A failure leaves a listed file that cannot be downloaded.
2. **Object, then row.** A failure leaves an object that no one can see.
3. **Pending row, object, then mark ready.** Every incomplete upload is discoverable. It needs a status column, an update right for the API and a cleanup job.
4. **Store the bytes in PostgreSQL.** One transaction covers both. Backups and memory use then grow with every file, and later milestones lose S3 multipart and versioning.

## Decision

Option 2, plus compensation: after a failed insert, delete the object only when the database confirms that the row does not exist.

## Consequences

- Users never see a file whose bytes were not stored.
- An unreachable database leaves an orphan. The log event `orphan_possible` names it.

The best argument against this choice is that option 3 finds incomplete uploads with a simple query, while orphans here require comparing two systems. Revisit in milestone 02, where an upload lasts minutes and an explicit in-progress state is needed anyway.

**Update, milestone 02:** large uploads use option 3, see [decision 5](0005-upload-state-in-postgresql.md). Small uploads keep option 2.
