-- Milestone 03: every file, folder and upload belongs to an owner.

CREATE TABLE owners (
    id         uuid        PRIMARY KEY,
    name       text        NOT NULL UNIQUE CHECK (name ~ '^[a-z][a-z0-9-]{0,30}$'),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Two local test identities. Nothing proves who is asking until there is a sign-in.
INSERT INTO owners (id, name) VALUES
    ('00000000-0000-4000-8000-000000000001', 'local'),
    ('00000000-0000-4000-8000-000000000002', 'guest');

-- A folder knows its parent. No parent means: directly in the owner's top level.
CREATE TABLE folders (
    id         uuid        PRIMARY KEY,
    owner_id   uuid        NOT NULL REFERENCES owners,
    parent_id  uuid        CHECK (parent_id <> id),
    name       text        NOT NULL CHECK (char_length(name) BETWEEN 1 AND 255
                                           AND name !~ '/' AND name NOT IN ('.', '..')),
    created_at timestamptz NOT NULL DEFAULT now(),
    -- Without NULLS NOT DISTINCT, two top-level folders could share a name.
    UNIQUE NULLS NOT DISTINCT (owner_id, parent_id, name),
    -- The pair below lets other tables ask for "this folder AND this owner".
    UNIQUE (id, owner_id),
    FOREIGN KEY (parent_id, owner_id) REFERENCES folders (id, owner_id)
);

-- Existing rows need an owner before the column can be NOT NULL: add, fill, tighten.
ALTER TABLE files
    ADD COLUMN owner_id  uuid REFERENCES owners,
    ADD COLUMN folder_id uuid,
    ADD FOREIGN KEY (folder_id, owner_id) REFERENCES folders (id, owner_id);
UPDATE files SET owner_id = '00000000-0000-4000-8000-000000000001';
ALTER TABLE files ALTER COLUMN owner_id SET NOT NULL;

ALTER TABLE uploads
    ADD COLUMN owner_id  uuid REFERENCES owners,
    ADD COLUMN folder_id uuid,
    -- Deleting a folder must not lose an upload: it continues to the top level.
    ADD FOREIGN KEY (folder_id, owner_id) REFERENCES folders (id, owner_id)
        ON DELETE SET NULL (folder_id);
UPDATE uploads SET owner_id = '00000000-0000-4000-8000-000000000001';
ALTER TABLE uploads ALTER COLUMN owner_id SET NOT NULL;

GRANT SELECT ON owners TO vaultora_app;
GRANT SELECT, INSERT, DELETE, UPDATE (name, parent_id) ON folders TO vaultora_app;
-- A file may be renamed and moved. Its size, hash, key and owner may not change.
GRANT UPDATE (original_name, folder_id) ON files TO vaultora_app;
