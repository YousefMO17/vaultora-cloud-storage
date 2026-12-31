#!/bin/sh
# Runs once, after the tables exist. The API and the worker share this role.
# Finished files can only be added. Upload rows also change state, but nothing
# here can delete a row.
set -eu

psql --set=ON_ERROR_STOP=1 --set=app_password="$POSTGRES_APP_PASSWORD" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE vaultora_app LOGIN PASSWORD :'app_password';
GRANT SELECT, INSERT ON files TO vaultora_app;
GRANT SELECT, INSERT, UPDATE ON uploads, upload_parts TO vaultora_app;
SQL
