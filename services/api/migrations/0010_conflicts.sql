-- Milestone 06: two people edited the same version of a file. Both results stay visible.

-- The later one is stored as an ordinary file next to the original. This row remembers that the
-- two belong together, until somebody decides. A conflict is open while both files are in use:
-- moving either of them to the trash hides it, and bringing the file back shows it again.
CREATE TABLE conflicts (
    copy_id      uuid        PRIMARY KEY REFERENCES files ON DELETE CASCADE,
    file_id      uuid        NOT NULL REFERENCES files ON DELETE CASCADE,
    owner_id     uuid        NOT NULL REFERENCES owners,
    -- The version that the copy was edited from. NULL: the sender knew of no such file.
    base_version integer,
    -- Which device sent the copy, in its own words. It is a label, not proof.
    device       text        NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (copy_id <> file_id)
);
CREATE INDEX conflicts_by_owner ON conflicts (owner_id, created_at);
CREATE INDEX conflicts_by_file ON conflicts (file_id);

GRANT SELECT, INSERT, DELETE, UPDATE (file_id, base_version) ON conflicts TO vaultora_app;

-- A large upload may take days. What it was edited from is compared at the end, not at the start.
ALTER TABLE uploads ADD COLUMN base text;
ALTER TABLE uploads ADD COLUMN device text NOT NULL DEFAULT '';
