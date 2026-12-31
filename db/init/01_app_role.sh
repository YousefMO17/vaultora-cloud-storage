#!/bin/sh
# Runs once, only when PostgreSQL starts with an empty data volume.
# It creates the login that the API and the worker share. The tables and the
# rights on them come from the numbered files in services/api/migrations.
set -eu

psql --set=ON_ERROR_STOP=1 --set=app_password="$POSTGRES_APP_PASSWORD" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE vaultora_app LOGIN PASSWORD :'app_password';
SQL
