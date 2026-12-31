-- Milestone 04: a file is a name with a history. Bytes belong to its versions.

CREATE TABLE versions (
    file_id       uuid        NOT NULL REFERENCES files ON DELETE CASCADE,
    number        integer     NOT NULL CHECK (number > 0),
    -- Not unique: a restored version is a new row that points to the old bytes.
    object_key    text        NOT NULL,
    size_bytes    bigint      NOT NULL CHECK (size_bytes >= 0),
    sha256        text        NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    content_type  text        NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    replaced_at   timestamptz,
    restored_from integer,
    PRIMARY KEY (file_id, number)
);

-- Every file so far becomes version 1 of itself. No object is touched.
INSERT INTO versions (file_id, number, object_key, size_bytes, sha256, content_type, created_at)
SELECT id, 1, object_key, size_bytes, sha256, content_type, created_at FROM files;

ALTER TABLE files
    ADD COLUMN current_version integer NOT NULL DEFAULT 1,
    DROP COLUMN object_key,
    DROP COLUMN size_bytes,
    DROP COLUMN sha256,
    DROP COLUMN content_type;
ALTER TABLE files
    ALTER COLUMN current_version DROP DEFAULT,
    -- The current version always exists. A file and its first version need each other,
    -- so this is checked at COMMIT and not after each statement.
    ADD FOREIGN KEY (id, current_version) REFERENCES versions (file_id, number)
        DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX versions_by_object ON versions (object_key);
-- What retention looks for: versions that something newer has replaced.
CREATE INDEX versions_replaced ON versions (replaced_at) WHERE replaced_at IS NOT NULL;

-- History is added to and, by retention, removed. It is never rewritten.
GRANT SELECT, INSERT, DELETE, UPDATE (replaced_at) ON versions TO vaultora_app;
GRANT UPDATE (current_version) ON files TO vaultora_app;
