-- Milestone 02: one row per large upload. The id becomes the file id when the upload completes.
CREATE TABLE uploads (
    id                uuid        PRIMARY KEY,
    original_name     text        NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 255),
    content_type      text        NOT NULL,
    size_bytes        bigint      NOT NULL CHECK (size_bytes > 0),
    part_bytes        integer     NOT NULL CHECK (part_bytes >= 5242880),
    -- The name the object store gave this multipart upload.
    storage_upload_id text        NOT NULL,
    status            text        NOT NULL DEFAULT 'open' CHECK (status IN
                      ('open', 'completing', 'completed', 'cancelled', 'expired', 'failed')),
    -- Every accepted part adds its size, even when it replaces an earlier copy.
    -- Equal to size_bytes at the end means: nothing was sent twice.
    bytes_received    bigint      NOT NULL DEFAULT 0,
    -- False for a closed upload whose parts may still occupy the object store.
    storage_cleared   boolean     NOT NULL DEFAULT false,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);

-- One row per part whose bytes the object store has accepted.
CREATE TABLE upload_parts (
    upload_id  uuid    NOT NULL REFERENCES uploads,
    number     integer NOT NULL CHECK (number BETWEEN 1 AND 10000),
    size_bytes integer NOT NULL CHECK (size_bytes > 0),
    sha256     text    NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (upload_id, number)
);

GRANT SELECT, INSERT, UPDATE ON uploads, upload_parts TO vaultora_app;
