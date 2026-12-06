#!/usr/bin/env bash
set -euo pipefail

if ! pg_isready -q -h 127.0.0.1 -U collector -d monitor; then
    echo "postgres_unavailable" >&2
    exit 1
fi

if ! PGPASSWORD="$COLLECTOR_PASSWORD" psql -X -v ON_ERROR_STOP=1 \
    --host 127.0.0.1 --username collector --dbname monitor --command 'SELECT 1' >/dev/null 2>&1; then
    echo "collector_connection_failed" >&2
    exit 1
fi

check_source() {
    local name=$1
    local query=$2
    if ! PGPASSWORD="$COLLECTOR_PASSWORD" psql -X -v ON_ERROR_STOP=1 \
        --host 127.0.0.1 --username collector --dbname monitor --command "$query"; then
        echo "source_unavailable: $name" >&2
        exit 1
    fi
}

check_source pg_stat_database \
    "SELECT datid, xact_commit, xact_rollback, blks_read, temp_bytes, stats_reset
     FROM pg_stat_database WHERE datname = 'workload';"
check_source pg_stat_statements \
    "SELECT count(dbid), count(userid), count(queryid), count(toplevel),
            count(calls), count(total_exec_time), count(rows), count(stats_since)
     FROM public.pg_stat_statements;"
check_source pg_stat_bgwriter \
    "SELECT buffers_clean, maxwritten_clean, buffers_alloc, stats_reset FROM pg_stat_bgwriter;"

psql -X -v ON_ERROR_STOP=1 --username postgres --dbname monitor --file /opt/pg-lab/verify.sql
