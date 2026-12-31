-- Runs once, only when PostgreSQL starts with an empty data volume.
CREATE TABLE files (
    id            uuid        PRIMARY KEY,
    original_name text        NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 255),
    object_key    text        NOT NULL UNIQUE,
    size_bytes    bigint      NOT NULL CHECK (size_bytes >= 0),
    sha256        text        NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    content_type  text        NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
