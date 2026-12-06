"""Run a scripted pgbench profile against the local Compose laboratory."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .scenarios import phases


EXPORTS = {
    "snapshot_batches": (
        "monitor.snapshot_batches b",
        "b.*",
        "b.observed_at",
        "b.source_id = :'source'",
        "b.observed_at, b.snapshot_id",
    ),
    "db_stat_snapshots": (
        "monitor.snapshot_batches b JOIN monitor.db_stat_snapshots s USING (snapshot_id)",
        "s.*", "b.observed_at", "b.source_id = :'source'", "b.observed_at, b.snapshot_id",
    ),
    "statement_snapshots": (
        "monitor.snapshot_batches b JOIN monitor.statement_snapshots s USING (snapshot_id)",
        "s.*", "b.observed_at", "b.source_id = :'source'", "b.observed_at, b.snapshot_id, s.queryid",
    ),
    "bgwriter_snapshots": (
        "monitor.snapshot_batches b JOIN monitor.bgwriter_snapshots s USING (snapshot_id)",
        "s.*", "b.observed_at", "b.source_id = :'source'", "b.observed_at, b.snapshot_id",
    ),
    "metric_minutes": (
        "monitor.metric_minutes m", "m.*", "m.minute_end",
        "m.source_id = :'source'", "m.minute_end",
    ),
    "statement_minutes": (
        "monitor.statement_minutes m", "m.*", "m.minute_end",
        "m.source_id = :'source'", "m.minute_end, m.queryid",
    ),
    "bgwriter_minutes": (
        "monitor.bgwriter_minutes m", "m.*", "m.minute_end",
        """m.cluster_id IN (SELECT cluster_id FROM monitor.monitor_state WHERE source_id = :'source')""",
        "m.minute_end",
    ),
}
COMPOSE = ["docker", "compose"]
BENCH = [
    *COMPOSE, "exec", "-T", "postgres", "bash", "-c",
    'export PGPASSWORD="$BENCH_PASSWORD"; exec pgbench -h 127.0.0.1 -U bench "$@"', "pgbench",
]
ADMIN = [*COMPOSE, "exec", "-T", "postgres", "psql", "-X", "-U", "postgres", "-d", "monitor", "-v", "ON_ERROR_STOP=1"]
TRAINER = [
    *COMPOSE, "exec", "-T", "postgres", "bash", "-c",
    'export PGPASSWORD="$TRAINER_PASSWORD"; exec psql -X -h 127.0.0.1 -U forecast_trainer -d monitor "$@"',
    "psql", "-v", "ON_ERROR_STOP=1",
]


def now():
    return datetime.now(UTC)


def cpu_model():
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or platform.machine()


def run_command(command, **options):
    return subprocess.run(command, text=True, check=True, **options)


def output(command, **options):
    return run_command(command, stdout=subprocess.PIPE, **options).stdout.strip()


def write_manifest(directory, manifest):
    temporary = directory / "manifest.json.tmp"
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    temporary.replace(directory / "manifest.json")


def database_scale(initialize):
    exists = output([
        *COMPOSE, "exec", "-T", "postgres", "psql", "-X", "-U", "postgres", "-d", "workload",
        "-Atc", "SELECT to_regclass('public.pgbench_accounts') IS NOT NULL",
    ]) == "t"
    if initialize and exists:
        raise ValueError("load tables already exist; use the existing scale or initialize a separate laboratory")
    if not exists:
        if initialize is None:
            raise ValueError("pgbench tables are missing; pass --init with the desired scale")
        run_command([*BENCH, "-i", "-s", str(initialize), "workload"])
    return int(output([
        *COMPOSE, "exec", "-T", "postgres", "psql", "-X", "-U", "postgres", "-d", "workload",
        "-Atc", "SELECT count(*) FROM public.pgbench_branches",
    ]))


def export_observations(args, directory, start, finish):
    for name, (table, projection, timestamp, where, order) in EXPORTS.items():
        is_minute = name.endswith("_minutes")
        since = start.replace(second=0, microsecond=0) + timedelta(minutes=1) if is_minute else start - timedelta(minutes=1)
        until = finish.replace(second=0, microsecond=0) if is_minute else finish + timedelta(minutes=1)
        with (directory / f"{name}.csv").open("w", encoding="utf-8", newline="") as stream:
            run_command(
                [*ADMIN, "-q", "-v", f"source={args.source_id}", "-v", f"since={since.isoformat()}", "-v", f"until={until.isoformat()}"],
                input=f"""COPY (SELECT {projection} FROM {table}
                          WHERE ({where}) AND {timestamp} BETWEEN :'since' AND :'until'
                          ORDER BY {order}) TO STDOUT WITH (FORMAT CSV, HEADER);""",
                stdout=stream,
            )


def register_experiment(args, directory, manifest):
    run_command(
        [
            *TRAINER, "-q", "-v", f"run={args.run_id}", "-v", f"source={args.source_id}",
            "-v", f"schema={manifest['schema_version']}",
            "-v", "parameters=" + json.dumps(manifest["parameters"]),
            "-v", "provenance=" + json.dumps({
                "revision": manifest["revision"],
                "started_at": manifest["started_at"],
                "ended_at": manifest["ended_at"],
                "postgres": manifest["postgres"],
            }),
            "-v", "artifacts=" + json.dumps({"directory": str(directory)}),
        ],
        input="""INSERT INTO monitor.experiment_runs
                   (experiment_run_id, source_id, parameters, provenance, schema_version, artifacts)
                 VALUES (:'run', :'source', :'parameters', :'provenance', :'schema', :'artifacts');""",
    )


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("S1", "S2", "S3", "S4"))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--source-id", default=os.environ.get("SOURCE_ID"))
    parser.add_argument("--duration", type=int, required=True, metavar="SECONDS")
    parser.add_argument("--phase-seconds", type=int, default=300)
    parser.add_argument("--spike-phase", type=int, help="zero-based phase index for S4")
    parser.add_argument("--low-tps", type=int, default=15)
    parser.add_argument("--high-tps", type=int, default=60)
    parser.add_argument("--clients", type=int, default=4)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--seed", type=int, default=9381)
    parser.add_argument("--init", type=int, metavar="SCALE")
    parser.add_argument("--label", default="primary")
    parser.add_argument("--settle-seconds", type=int, default=12)
    parser.add_argument("--no-export", action="store_true", help="skip exports for an overhead control without sampling")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", args.run_id):
        parser.error("--run-id must be a simple identifier, up to 80 characters")
    if not (
        0 < args.phase_seconds <= args.duration
        and 0 < args.low_tps <= args.high_tps
        and 0 < args.jobs <= args.clients
        and args.seed >= 0
        and args.settle_seconds >= 0
        and (args.init is None or args.init > 0)
    ):
        parser.error("invalid duration, rates, client count, seed, scale or source")
    try:
        args.phases = list(phases(args.scenario, args.duration, args.phase_seconds, args.low_tps, args.high_tps, args.spike_phase))
    except ValueError as error:
        parser.error(str(error))
    return args


def main():
    args = parse_args()
    directory = Path("runs") / args.run_id
    directory.mkdir(parents=True)
    scale = database_scale(args.init)
    container = output([*COMPOSE, "ps", "-q", "postgres"])
    collector_settings = {}
    if not args.no_export:
        names = ("SOURCE_ID", "TARGET_DATABASE", "CLUSTER_ID", "POLL_SECONDS", "MAX_SNAPSHOT_GAP_SECONDS")
        values = output([*COMPOSE, "exec", "-T", "collector", "printenv", *names]).splitlines()
        collector_settings = dict(zip(names, values, strict=True))
        if collector_settings["TARGET_DATABASE"] != "workload":
            raise ValueError("collector must be configured for the workload database")
    args.source_id = args.source_id or collector_settings.get("SOURCE_ID", "workload")
    manifest = {
        "run_id": args.run_id,
        "revision": output(["git", "rev-parse", "HEAD"]),
        "tracked_changes": bool(output(["git", "status", "--porcelain", "--untracked-files=no"])),
        "python": platform.python_version(),
        "os": platform.platform(),
        "cpu_model": cpu_model(),
        "cpu_count": os.cpu_count(),
        "memory_bytes": os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else None,
        "worktree_disk_bytes": shutil.disk_usage(".").total,
        "postgres": output([*ADMIN, "-Atc", "SHOW server_version"]),
        "docker": output(["docker", "version", "--format", "{{.Server.Version}}"]),
        "compose": output([*COMPOSE, "version", "--short"]),
        "container_limits": json.loads(output([
            "docker", "inspect", "--format",
            '{"memory_bytes":{{.HostConfig.Memory}},"nano_cpus":{{.HostConfig.NanoCpus}},"image_id":{{json .Image}}}',
            container,
        ])),
        "schema_version": output([*ADMIN, "-Atc", "SELECT name FROM monitor.schema_migrations ORDER BY name DESC LIMIT 1"]),
        "collector": collector_settings,
        "parameters": {
            key: value for key, value in vars(args).items() if key not in {"phases"}
        } | {"scale": scale},
        "phases": [],
        "state": "running",
    }
    start = now()
    manifest["started_at"] = start.isoformat()
    write_manifest(directory, manifest)
    try:
        for index, phase in enumerate(args.phases):
            command = [
                *BENCH, "-n", "-c", str(args.clients), "-j", str(args.jobs), "-R", str(phase.rate_tps),
                "-T", str(phase.duration_seconds), f"--random-seed={args.seed + index}", "-s", str(scale),
                "-f", f"/opt/pgbench-scenarios/{phase.script}", "workload",
            ]
            log_name = f"phase-{index:04d}.log"
            record = vars(phase) | {"index": index, "command": command, "started_at": now().isoformat(), "log": log_name}
            manifest["phases"].append(record)
            write_manifest(directory, manifest)
            with (directory / log_name).open("w", encoding="utf-8", newline="") as log:
                run_command(command, stdout=log, stderr=subprocess.STDOUT)
            record["ended_at"] = now().isoformat()
        finish = now()
        manifest["ended_at"] = finish.isoformat()
        if not args.no_export:
            time.sleep(args.settle_seconds)
            export_observations(args, directory, start, finish)
            register_experiment(args, directory, manifest)
        manifest["state"] = "complete"
    except (KeyboardInterrupt, OSError, subprocess.CalledProcessError):
        manifest["state"] = "failed"
        raise
    finally:
        write_manifest(directory, manifest)
    print(directory)


if __name__ == "__main__":
    main()
