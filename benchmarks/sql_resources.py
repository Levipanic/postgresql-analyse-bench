"""Measure server-side forecast execution time with EXPLAIN ANALYZE."""

import argparse
import csv
import json
from pathlib import Path

from .run import COMPOSE, output


SCHEDULER = [
    *COMPOSE, "exec", "-T", "postgres", "bash", "-c",
    'export PGPASSWORD="$SCHEDULER_PASSWORD"; exec psql -XqAt -h 127.0.0.1 -U scheduler -d monitor "$@"',
    "psql", "-v", "ON_ERROR_STOP=1",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", default="workload")
    parser.add_argument("--repeats", type=int, default=15)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    explain = """EXPLAIN (ANALYZE, FORMAT JSON)
        SELECT count(*) FROM monitor.forecast_tps(:'source', :'origin', :'model', :steps);"""
    query = """
        SELECT origin_at AS origin, model_version_id AS model, steps
        FROM monitor.forecast_runs WHERE source_id = :'source'
        ORDER BY origin_at DESC, issued_at DESC LIMIT 1
        \\gset
        \\o /dev/null
    """ + explain + "\n\\o\n" + (
        "SELECT json_build_object('origin_at', :'origin', 'model_version_id', :'model', 'steps', :steps);\n"
        + (explain + "\n") * args.repeats
    )
    remaining = output([*SCHEDULER, "-v", f"source={args.source}"], input=query)
    decoder = json.JSONDecoder()
    metadata, position = decoder.raw_decode(remaining)
    remaining = remaining[position:].lstrip()
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["origin_at", "model_version_id", "steps", "repeat", "sql_execution_ms"])
        writer.writeheader()
        for repetition in range(1, args.repeats + 1):
            data, position = decoder.raw_decode(remaining)
            writer.writerow(metadata | {"repeat": repetition, "sql_execution_ms": data[0]["Execution Time"]})
            remaining = remaining[position:].lstrip()


if __name__ == "__main__":
    main()
