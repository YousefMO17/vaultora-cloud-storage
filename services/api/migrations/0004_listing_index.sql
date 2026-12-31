-- "The newest files in this folder" reads one short range of this index.
-- The columns follow the query: equal, equal, then the sort order.
CREATE INDEX files_newest_in_folder ON files (owner_id, folder_id, created_at DESC, id DESC);
