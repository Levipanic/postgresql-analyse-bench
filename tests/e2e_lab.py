"""Exercise the packaged application with pgbench on an isolated Compose project."""

import argparse
import json
import os
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
BENCH = 'export PGPASSWORD="$BENCH_PASSWORD"; exec pgbench -h 127.0.0.1 -U bench "$@"'


def until(description, timeout, predicate):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = predicate()
            if result:
                return result
        except (ConnectionError, URLError, TimeoutError):
            pass
        time.sleep(2)
    raise AssertionError(description)


def request(base, path):
    try:
        response = urlopen(base + path, timeout=8)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def get(base, path):
    status, body = request(base, path)
    assert status == 200, (path, status, body)
    return body


def data_from_live_alert(base):
    status, response = request(base, "/api/v1/forecast/latest?horizon_minutes=30")
    if status == 503:
        return None
    assert status == 200, response
    forecast = response["forecast"]
    if response["state"] == "ready" and forecast and forecast["alert"] and forecast["points"][0]["actual_tps"] is None:
        return forecast
    return None


def archive_with_fact(base, path, original):
    archived = get(base, path)
    assert archived["run"] == original["run"]
    assert [point["predicted_tps"] for point in archived["points"]] == [
        point["predicted_tps"] for point in original["points"]
    ]
    assert archived["alert"] is not None
    return archived if archived["points"][0]["actual_tps"] is not None else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--project", required=True)
    parser.add_argument("--postgres-port", type=int, required=True)
    parser.add_argument("--api-port", type=int, required=True)
    parser.add_argument("--subnet")
    parser.add_argument("--without-faults", action="store_true")
    args = parser.parse_args()
    if not args.project.startswith("pgforecast-e2e-") or not all(character.isalnum() or character in "-_" for character in args.run_id):
        parser.error("use a dedicated pgforecast-e2e-* project and a simple run ID")
    os.chdir(ROOT)
    artifacts = ROOT / "runs" / args.run_id
    artifacts.mkdir(parents=True)
    env = os.environ | {
        "COMPOSE_PROJECT_NAME": args.project, "POSTGRES_PORT": str(args.postgres_port),
        "API_PORT": str(args.api_port), "COMPOSE_SUBNET": args.subnet or "",
        "SOURCE_ID": "workload", "TARGET_DATABASE": "workload", "CLUSTER_ID": args.project,
        "POLL_SECONDS": "2", "MAX_SNAPSHOT_GAP_SECONDS": "7", "SCHEDULER_INTERVAL_SECONDS": "4",
        "SNAPSHOT_STALE_SECONDS": "8", "ALERT_THRESHOLD_TPS": "5", "MIN_EXCEEDANCE_MINUTES": "2",
    }
    compose = ["docker", "compose"]
    base = f"http://127.0.0.1:{args.api_port}"
    pgbench = [*compose, "exec", "-T", "postgres", "bash", "-c", BENCH, "pgbench"]
    experiment = []
    report = {
        "run_id": args.run_id, "project": args.project, "host": platform.platform(),
        "python": platform.python_version(), "started_at": datetime.now(UTC).isoformat(),
        "commands": experiment, "checks": [], "result": "failed",
    }
    if Path("/etc/os-release").is_file():
        report["distribution"] = Path("/etc/os-release").read_text().strip()

    def run(command, **kwargs):
        experiment.append(command)
        return subprocess.run(command, env=env, check=True, **kwargs)

    def storage_state():
        return get(base, "/api/v1/status")

    bench_process = None
    bench_log = None
    started_lab = False
    try:
        report["revision"] = run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        report["docker"] = run(["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True).stdout.strip()
        report["compose"] = run([*compose, "version", "--short"], capture_output=True, text=True).stdout.strip()
        volumes = run(
            ["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={args.project}"],
            capture_output=True, text=True,
        )
        if volumes.stdout.strip():
            raise ValueError("Choose a fresh Compose project; the test initializes pgbench tables.")
        started_lab = True
        run([*compose, "up", "-d", "--build", "--wait", "postgres"])
        run([*compose, "exec", "-T", "postgres", "bash", "/opt/pg-lab/verify.sh"])
        run(["bash", "sql/migrate.sh"])
        for name in ("storage", "forecast"):
            with (ROOT / "sql" / "checks" / f"{name}.sql").open("rb") as script:
                run([*compose, "exec", "-T", "postgres", "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "monitor"], stdin=script)
        run([*pgbench, "-i", "-s", "1", "workload"])
        run([*compose, "up", "-d", "--build", "--wait", "collector", "scheduler", "api"])
        assert get(base, "/healthz") == {"status": "ok"}

        bench_command = [*pgbench, "-n", "-c", "2", "-j", "2", "-R", "35", "-T", "310", "--random-seed=901", "workload"]
        experiment.append(bench_command)
        bench_log = (artifacts / "pgbench.log").open("wb")
        bench_process = subprocess.Popen(bench_command, env=env, stdout=bench_log, stderr=subprocess.STDOUT)
        forecast = until("real workload was not published with an alert", 265, lambda: data_from_live_alert(base))
        assert forecast["alert"]["threshold_tps"] == 5 and forecast["alert"]["peak_tps"] > 5
        run_id = forecast["run"]["run_id"]
        archive_path = f"/api/v1/forecasts/{run_id}"
        short = get(base, archive_path + "?horizon_minutes=15")
        assert [point["predicted_tps"] for point in short["points"]] == [
            point["predicted_tps"] for point in forecast["points"][:15]
        ]
        report["checks"].append("pgbench_to_alert_and_both_horizons")
        report["first_publish"] = forecast
        archived = until("the archive never received its first actual minute", 95, lambda: archive_with_fact(base, archive_path, forecast))
        report["archive"] = archived
        report["checks"].append("archive_joins_real_fact_without_rewriting_forecast")
        if bench_process.wait(timeout=125) != 0:
            raise RuntimeError("controlled pgbench failed")

        invalid = request(base, "/api/v1/forecast/latest?horizon_minutes=31")
        assert invalid == (422, {"code": "invalid_input", "message": "Некорректные параметры запроса."})
        report["checks"].append("roles_sql_migrations_and_public_validation")

        if not args.without_faults:
            run([*compose, "stop", "collector"])
            stale = until("collector gap not exposed by API", 30, lambda: (
                status if (status := storage_state())["forecast_state"] == "stale" else None
            ))
            assert stale["last_successful_snapshot_at"]
            assert get(base, "/api/v1/forecast/latest")["quiet_window"] is None
            report["collector_gap"] = stale
            report["checks"].append("collector_gap_preserves_snapshot_and_marks_forecast_stale")
            run([*compose, "up", "-d", "--no-deps", "collector"])
            until("collector did not resume", 30, lambda: (
                storage_state()["last_successful_snapshot_at"] != stale["last_successful_snapshot_at"]
            ))
            cached = storage_state()
            run([*compose, "stop", "postgres"])
            failure = storage_state()
            assert failure["storage_state"] == "unavailable"
            assert failure["last_successful_snapshot_at"] >= cached["last_successful_snapshot_at"]
            assert request(base, "/api/v1/forecast/latest") == (
                503, {"code": "storage_unavailable", "message": "Хранилище временно недоступно."},
            )
            report["warm_outage"] = failure
            run([*compose, "up", "-d", "--wait", "--no-deps", "--force-recreate", "api"])
            cold = storage_state()
            assert cold["storage_state"] == "unavailable" and cold["last_successful_snapshot_at"] is None
            report["cold_outage"] = cold
            run([*compose, "up", "-d", "--wait", "postgres"])
            recovered = until("scheduler did not publish after recovery", 280, lambda: (
                response if (response := get(base, "/api/v1/forecast/latest"))["state"] == "ready" else None
            ))
            assert recovered["forecast"]["run"]["origin_at"] > forecast["run"]["origin_at"]
            report["recovered_forecast"] = recovered["forecast"]["run"]
            report["checks"].append("full_outage_cold_start_and_forecast_recovery")

        reports = run([*compose, "logs", "--no-color", "api", "collector", "scheduler"], capture_output=True, text=True)
        (artifacts / "services.log").write_text(reports.stdout, encoding="utf-8")
        assert not any(term in reports.stdout for term in ("postgresql://", "local-collector", "local-api", "local-scheduler", "password authentication failed"))
        report["result"] = "passed"
        print(artifacts / "report.json")
    finally:
        if bench_process is not None and bench_process.poll() is None:
            bench_process.terminate()
        if bench_log is not None:
            bench_log.close()
        report["finished_at"] = datetime.now(UTC).isoformat()
        (artifacts / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        if started_lab:
            subprocess.run([*compose, "stop", "api", "scheduler", "collector", "postgres"], env=env, check=False)


if __name__ == "__main__":
    main()
