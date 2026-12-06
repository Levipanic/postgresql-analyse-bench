#!/usr/bin/env bash
set -euo pipefail

psql -X -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
    --file /opt/pg-lab/init.sql
