#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ $# -lt 4 ]]; then
    echo "Usage: bash benchmarks/laboratory.sh PROJECT PORT SUBNET SCENARIO [runner arguments...]" >&2
    exit 2
fi
export COMPOSE_PROJECT_NAME=$1 POSTGRES_PORT=$2 COMPOSE_SUBNET=$3
shift 3

docker compose up -d --wait postgres
bash sql/migrate.sh
docker compose up -d --build --no-deps collector
trap 'docker compose stop collector postgres' EXIT
python3 -m benchmarks.run "$@"
