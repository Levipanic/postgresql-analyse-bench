#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

revision=$(git rev-parse HEAD)
dirty=$(git status --porcelain -- benchmarks src docker tests compose.yaml)
if [[ -n $dirty ]]; then dirty=true; else dirty=false; fi
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$PWD:/work" -w /work \
    -e EVALUATION_REVISION="$revision" -e EVALUATION_DIRTY="$dirty" \
    trainer python -m benchmarks.evaluate "$@"
