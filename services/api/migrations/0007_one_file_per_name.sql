-- From here on, a second notes.txt in the same folder is version 2 of the first one.

-- Earlier releases allowed equal names. We cannot know whether those files belong
-- together, so none is merged: the newest keeps its name, the others get their id added.
UPDATE files SET original_name =
    regexp_replace(left(files.original_name, 240), '^(.+?)(\.[^.]*)?$', '\1 (' || left(files.id::text, 8) || ')\2')
FROM (
    SELECT id, row_number() OVER (
        PARTITION BY owner_id, folder_id, original_name ORDER BY created_at DESC, id DESC
    ) AS position
    FROM files
) AS same_name
WHERE same_name.id = files.id AND same_name.position > 1;

CREATE UNIQUE INDEX files_one_per_name ON files (owner_id, folder_id, original_name)
    NULLS NOT DISTINCT WHERE deleted_at IS NULL;
