#!/usr/bin/env bash
set -euo pipefail

existing=$(psql -X -At -v ON_ERROR_STOP=1 -c "SELECT to_regclass('public.pgbench_accounts') IS NOT NULL")
if [[ $existing == f ]]; then
    pgbench -i -s 1 "$PGDATABASE"
fi
pgbench -n -c 2 -j 2 -R 35 -T 330 --random-seed=901 "$PGDATABASE"
