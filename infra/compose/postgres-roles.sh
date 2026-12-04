#!/bin/sh
set -eu

# These credentials enter psql via its environment and are quoted as SQL literals.
SYNAPSEX_MIGRATOR_PASSWORD=$(cat /run/secrets/db_migrator_password)
SYNAPSEX_RUNTIME_PASSWORD=$(cat /run/secrets/db_runtime_password)
export SYNAPSEX_MIGRATOR_PASSWORD SYNAPSEX_RUNTIME_PASSWORD
psql --no-psqlrc --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv migrator_password SYNAPSEX_MIGRATOR_PASSWORD
\getenv runtime_password SYNAPSEX_RUNTIME_PASSWORD
BEGIN;
CREATE ROLE synapsex_migrator LOGIN PASSWORD :'migrator_password';
CREATE ROLE synapsex_runtime LOGIN PASSWORD :'runtime_password';
ALTER DATABASE synapsex OWNER TO synapsex_migrator;
REVOKE ALL ON DATABASE synapsex FROM PUBLIC;
GRANT CONNECT ON DATABASE synapsex TO synapsex_runtime;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO synapsex_runtime;
COMMIT;
SQL
