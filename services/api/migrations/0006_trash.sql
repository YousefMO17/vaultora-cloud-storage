-- Deleting a file hides it first. Its rows and bytes stay until retention ends.

ALTER TABLE files
    ADD COLUMN deleted_at   timestamptz,
    -- The way back: the folder it was in, and the names of that folder's path. The folder
    -- itself may be deleted by then, so there is no foreign key. The names rebuild it.
    ADD COLUMN deleted_from uuid,
    ADD COLUMN deleted_path text[],
    -- A deleted file is in no folder, so it cannot keep a folder from being deleted.
    ADD CHECK (deleted_at IS NULL OR folder_id IS NULL),
    ADD CHECK ((deleted_at IS NULL) = (deleted_path IS NULL)),
    ADD CHECK (deleted_at IS NOT NULL OR deleted_from IS NULL);

-- Lists show files that are not deleted, so their index holds only those.
DROP INDEX files_newest_in_folder;
CREATE INDEX files_newest_in_folder ON files (owner_id, folder_id, created_at DESC, id DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX files_in_trash ON files (owner_id, deleted_at DESC, id DESC)
    WHERE deleted_at IS NOT NULL;
-- Retention asks across all owners: what has been in the trash the longest?
CREATE INDEX files_trash_age ON files (deleted_at) WHERE deleted_at IS NOT NULL;

-- Bytes that lost their last row. Written in the same transaction that removes the
-- row, so no crash can forget them. The worker deletes the object, then this row.
CREATE TABLE object_deletions (
    object_key   text        PRIMARY KEY,
    requested_at timestamptz NOT NULL DEFAULT now()
);

GRANT UPDATE (deleted_at, deleted_from, deleted_path) ON files TO vaultora_app;
GRANT DELETE ON files TO vaultora_app;
GRANT SELECT, INSERT, DELETE ON object_deletions TO vaultora_app;
