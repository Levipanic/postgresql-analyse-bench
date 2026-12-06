#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
prefix=${1:?Supply the run prefix used for benchmarks/suite.sh}

docker compose build trainer
for trial in primary control; do
    for scenario in 1 2 3 4; do
        bash benchmarks/evaluate_run.sh "runs/$prefix-$trial-s$scenario"
    done
done
PYTHONPATH=src python3 -m benchmarks.summarize "$prefix"
