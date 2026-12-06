"""Measure pgbench with sampling disabled and at two sampling cadences."""

import argparse
import csv
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

from .run import BENCH, COMPOSE, database_scale, output, run_command


def parse_log(log):
    pattern = {
        "tps": r"^tps = ([\d.]+)",
        "latency_ms": r"^latency average = ([\d.]+)",
        "failed_transactions": r"^number of failed transactions: (\d+)",
    }
    return {key: float(re.search(regex, log, re.MULTILINE)[1]) for key, regex in pattern.items()}


def stats():
    ids = output([*COMPOSE, "ps", "-q", "postgres", "collector"]).splitlines()
    return [
        json.loads(line) for line in output(["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids]).splitlines()
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--rate", type=int, default=400)
    parser.add_argument("--init", type=int)
    args = parser.parse_args()
    if min(args.seconds, args.warmup, args.repeats, args.rate) < 1:
        parser.error("duration, warm-up, repeats and rate must be positive")
    directory = args.output
    directory.mkdir(parents=True)
    scale = database_scale(args.init)
    records = []
    metadata = {
        "started_at": datetime.now(UTC).isoformat(),
        "revision": output(["git", "rev-parse", "HEAD"]),
        "server": output([*COMPOSE, "exec", "-T", "postgres", "pgbench", "--version"]),
        "scale": scale, "repeats": args.repeats, "rate_tps": args.rate,
        "measurement_seconds": args.seconds, "warmup_seconds": args.warmup,
        "memory_method": "docker stats --no-stream immediately after each measurement",
        "commands": [],
    }
    base = [
        *BENCH, "-c", "4", "-j", "2", "-n", "-R", str(args.rate), "-s", str(scale),
        "-f", "/opt/pgbench-scenarios/activity.sql",
    ]
    try:
        for repetition in range(args.repeats):
            options = [0, 10, 5]
            options = options[repetition % 3:] + options[:repetition % 3]
            for cadence in options:
                if cadence:
                    run_command(
                        [*COMPOSE, "up", "-d", "--no-deps", "collector"],
                        env=os.environ | {"POLL_SECONDS": str(cadence)},
                    )
                else:
                    run_command([*COMPOSE, "stop", "collector"])
                name = f"r{repetition + 1}-poll-{cadence}"
                seed = str(2345 + repetition)
                warmup = [*base, f"--random-seed={seed}", "-T", str(args.warmup), "workload"]
                measured = [*base, f"--random-seed={seed}", "-T", str(args.seconds), "workload"]
                metadata["commands"].append({"sampling_seconds": cadence, "warmup": warmup, "measured": measured})
                output(warmup)
                log = output(measured)
                (directory / f"{name}.log").write_text(log + "\n", encoding="utf-8")
                measurements = stats()
                (directory / f"{name}-memory.json").write_text(json.dumps(measurements, indent=2), encoding="utf-8")
                records.append({
                    "repetition": repetition + 1, "sampling_seconds": cadence, **parse_log(log),
                    "memory_file": f"{name}-memory.json",
                })
    finally:
        (directory / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        if records:
            with (directory / "resources.csv").open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=records[0])
                writer.writeheader()
                writer.writerows(records)
        run_command([*COMPOSE, "stop", "collector"])


if __name__ == "__main__":
    main()
