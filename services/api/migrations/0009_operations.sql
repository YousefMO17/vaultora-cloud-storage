-- What a client asked for, under a number that the client chose. When an answer gets lost, the
-- client asks again with the same number and receives the first result instead of a second one.
CREATE TABLE operations (
    owner_id   uuid        NOT NULL REFERENCES owners,
    id         uuid        NOT NULL,
    file_id    uuid        NOT NULL,
    version    integer     NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, id),
    -- The answer goes when the version it names goes.
    FOREIGN KEY (file_id, version) REFERENCES versions ON DELETE CASCADE
);
CREATE INDEX operations_by_version ON operations (file_id, version);
CREATE INDEX operations_age ON operations (created_at);

GRANT SELECT, INSERT, DELETE ON operations TO vaultora_app;
