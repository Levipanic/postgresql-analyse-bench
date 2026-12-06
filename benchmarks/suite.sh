#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

prefix=${1:?Supply a unique run prefix}
if [[ ! $prefix =~ ^[a-z0-9][a-z0-9-]{0,24}$ ]]; then
    echo "Prefix must contain 1–25 lowercase letters, digits or hyphens" >&2
    exit 2
fi

mkdir -p runs
mkdir "runs/$prefix-launch"
pids=()
for index in 0 1 2 3; do
    scenario=$((index + 1))
    for trial in primary control; do
        if [[ $trial == primary ]]; then
            slot=$index
            low=15 high=60 scale=1
        else
            slot=$((index + 4))
            low=20 high=48 scale=2
        fi
        id="$prefix-$trial-s$scenario"
        bash benchmarks/laboratory.sh "pgforecast-$id" "$((55441 + slot))" "172.30.$((121 + slot)).0/24" \
            "S$scenario" --run-id "$id" --label "$trial" --init "$scale" \
            --duration 18900 --phase-seconds 300 --low-tps "$low" --high-tps "$high" \
            > "runs/$prefix-launch/$id.log" 2>&1 &
        pids+=("$!")
    done
done

status=0
for pid in "${pids[@]}"; do
    wait "$pid" || status=1
done
exit "$status"
