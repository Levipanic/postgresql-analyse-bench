"""Capture a real laboratory release and its matching history from FastAPI."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import UUID


def get(base, path, **params):
    query = f"?{urlencode(params)}" if params else ""
    with urlopen(f"{base.rstrip('/')}/api/v1{path}{query}", timeout=10) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=UUID)
    parser.add_argument("--api", default="http://127.0.0.1:18055")
    parser.add_argument("--quiet-api", default="http://127.0.0.1:8000")
    parser.add_argument("--label", required=True, help="public identifier of the recorded laboratory run")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("archive.json"))
    args = parser.parse_args()
    archives = {str(h): get(args.api, f"/forecasts/{args.run_id}", horizon_minutes=h) for h in (15, 30)}
    points = archives["30"]["points"]
    if not archives["30"]["alert"] or not any(point["actual_tps"] is not None for point in points):
        parser.error("the saved release must include an alert and an observed point")
    if archives["15"]["points"] != points[:15]:
        parser.error("the release is not consistent across the two horizons")
    origin = datetime.fromisoformat(archives["30"]["run"]["origin_at"]).astimezone(UTC)
    end = datetime.fromisoformat(points[-1]["target_at"]).astimezone(UTC)
    interval = {"from": (origin - timedelta(minutes=30)).isoformat(), "to": (end + timedelta(minutes=1)).isoformat()}
    quiet = get(args.quiet_api, "/forecast/latest", task_duration_minutes=5)
    if quiet["state"] != "ready" or quiet["quiet_window"] is None:
        parser.error("a fresh, real background window must be available on --quiet-api")
    payload = {
        "provenance": {"label": args.label, "captured_at": datetime.now(UTC).isoformat()},
        "archives": archives,
        "status": get(args.api, "/status"),
        "history": get(args.api, "/metrics/history", **interval),
        "queries": get(args.api, "/queries/top", **interval, limit=10),
        "quiet_example": {"run": quiet["forecast"]["run"], "quiet_window": quiet["quiet_window"]},
    }
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
