-- Milestone 05: "what has changed since I last asked?"

-- One line of numbers per owner. A client remembers how far it has read.
CREATE TABLE change_heads (
    owner_id uuid   PRIMARY KEY REFERENCES owners,
    -- Which history these numbers belong to. A restored backup starts a new one,
    -- because it would give the same numbers to different changes.
    epoch    uuid   NOT NULL DEFAULT gen_random_uuid(),
    seq      bigint NOT NULL DEFAULT 0
);

-- One row per file or folder, not per event: the number of its LATEST change. A client that
-- was away for a month reads every item once, and reading from 0 gives the whole vault.
-- The row of a deleted item stays. It is how a client learns that the item is gone.
CREATE TABLE changes (
    item_id  uuid   PRIMARY KEY,
    owner_id uuid   NOT NULL REFERENCES owners,
    kind     text   NOT NULL CHECK (kind IN ('file', 'folder')),
    seq      bigint NOT NULL,
    UNIQUE (owner_id, seq)
);

INSERT INTO changes (item_id, owner_id, kind, seq)
SELECT id, owner_id, kind, row_number() OVER (PARTITION BY owner_id ORDER BY kind DESC, created_at, id)
FROM (
    SELECT id, owner_id, 'folder' AS kind, created_at FROM folders
    UNION ALL
    SELECT id, owner_id, 'file', created_at FROM files WHERE deleted_at IS NULL
) AS existing;
INSERT INTO change_heads (owner_id, seq)
SELECT o.id, coalesce(max(c.seq), 0) FROM owners o LEFT JOIN changes c ON c.owner_id = o.id
GROUP BY o.id;

-- Runs once per statement and numbers all rows it touched. "touched" is what the triggers
-- below call them. The row in change_heads stays locked until COMMIT, so the next change
-- waits for its number, and nobody can see 8 while 7 is still on its way. A sequence would
-- be faster and would not promise that.
CREATE FUNCTION note_changes() RETURNS trigger LANGUAGE plpgsql
    -- With the rights of its creator: the application may read this feed, not write it.
    SECURITY DEFINER SET search_path = public, pg_temp
AS $$
BEGIN
    WITH heads AS (
        INSERT INTO change_heads AS h (owner_id, seq)
        SELECT owner_id, count(*) FROM touched GROUP BY owner_id
        ON CONFLICT (owner_id) DO UPDATE SET seq = h.seq + EXCLUDED.seq
        RETURNING owner_id, seq
    )
    INSERT INTO changes (item_id, owner_id, kind, seq)
    SELECT t.id, t.owner_id, TG_ARGV[0],
           h.seq + 1 - row_number() OVER (PARTITION BY t.owner_id ORDER BY t.id)
    FROM touched t JOIN heads h USING (owner_id)
    ON CONFLICT (item_id) DO UPDATE SET seq = EXCLUDED.seq;
    RETURN NULL;
END
$$;

CREATE TRIGGER file_added AFTER INSERT ON files
    REFERENCING NEW TABLE AS touched FOR EACH STATEMENT EXECUTE FUNCTION note_changes('file');
-- A deleted file is an update as well: it goes to the trash. Leaving the trash for good
-- changes nothing for a client, so there is no trigger for DELETE.
CREATE TRIGGER file_changed AFTER UPDATE ON files
    REFERENCING NEW TABLE AS touched FOR EACH STATEMENT EXECUTE FUNCTION note_changes('file');
CREATE TRIGGER folder_added AFTER INSERT ON folders
    REFERENCING NEW TABLE AS touched FOR EACH STATEMENT EXECUTE FUNCTION note_changes('folder');
CREATE TRIGGER folder_changed AFTER UPDATE ON folders
    REFERENCING NEW TABLE AS touched FOR EACH STATEMENT EXECUTE FUNCTION note_changes('folder');
CREATE TRIGGER folder_deleted AFTER DELETE ON folders
    REFERENCING OLD TABLE AS touched FOR EACH STATEMENT EXECUTE FUNCTION note_changes('folder');

GRANT SELECT ON changes, change_heads TO vaultora_app;
GRANT UPDATE (epoch) ON change_heads TO vaultora_app;
