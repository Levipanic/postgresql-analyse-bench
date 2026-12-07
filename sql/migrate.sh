#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
    "") client=(docker compose exec -T postgres psql) ;;
    --direct) client=(psql) ;;
    *) echo "Usage: bash sql/migrate.sh [--direct]" >&2; exit 2 ;;
esac

for migration in sql/migrations/[0-9]*.sql; do
    checksum=$(sha256sum "$migration")
    checksum=${checksum%% *}
    {
        cat <<'SQL'
BEGIN;
SELECT pg_advisory_xact_lock(791756417, 1);
CREATE SCHEMA IF NOT EXISTS monitor;
CREATE TABLE IF NOT EXISTS monitor.schema_migrations (
    name text PRIMARY KEY,
    checksum text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
SELECT EXISTS (
    SELECT FROM monitor.schema_migrations WHERE name = :'name'
) AS applied, EXISTS (
    SELECT FROM monitor.schema_migrations WHERE name = :'name' AND checksum <> :'checksum'
) AS changed
\gset
\if :changed
    \echo Migration checksum mismatch: :name
    DO $$ BEGIN RAISE EXCEPTION 'migration checksum mismatch'; END $$;
\endif
\if :applied
    \echo Already applied: :name
\else
    \echo Applying: :name
SQL
        cat "$migration"
        cat <<'SQL'
INSERT INTO monitor.schema_migrations (name, checksum) VALUES (:'name', :'checksum');
\endif
COMMIT;
SQL
    } | "${client[@]}" -X --quiet -v ON_ERROR_STOP=1 \
        --username postgres --dbname monitor -v name="${migration##*/}" -v checksum="$checksum"
done
