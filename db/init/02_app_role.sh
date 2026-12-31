#!/bin/sh
# Runs once after 01_schema.sql. The API gets a role that can only read and add rows.
set -eu

psql --set=ON_ERROR_STOP=1 --set=app_password="$POSTGRES_APP_PASSWORD" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE vaultora_app LOGIN PASSWORD :'app_password';
GRANT SELECT, INSERT ON files TO vaultora_app;
SQL
