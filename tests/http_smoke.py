"""Check FastAPI and the dashboard against a running Compose laboratory."""

import json
import sys
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen


BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def request(path, params=None, status=200):
    url = BASE + path + (f"?{urlencode(params)}" if params else "")
    try:
        response = urlopen(url, timeout=8)
    except HTTPError as error:
        response = error
    with response:
        assert response.status == status, (path, response.status, response.read())
        return response.read().decode()


def get(path, params=None, status=200):
    return json.loads(request(path, params, status))


def main():
    version = "/api/v1"
    now = datetime.now(UTC)
    assert get("/healthz") == {"status": "ok"}
    assert "/assets/dashboard.js" in request("/")
    assert "/metrics/history" in request("/assets/dashboard.js")
    status = get(version + "/status")
    assert status["storage_state"] == "ready", status
    assert len(status["sources"]) == 3
    span = {"from": (now - timedelta(hours=1)).isoformat(), "to": now.isoformat()}
    history = get(version + "/metrics/history", span)
    assert history["database_points"] and history["cluster_points"]
    queries = get(version + "/queries/top", span)["queries"]
    assert all(isinstance(query["query_id"], str) for query in queries)
    ranks = [query["total_exec_ms"] for query in queries]
    assert ranks == sorted(ranks, reverse=True)
    assert get(version + "/metrics/history", {"from": "INVALID"}, 422)["code"] == "invalid_input"
    bogus = "12345678-0000-4000-8000-000000000000"
    assert get(version + f"/forecasts/{bogus}", status=404)["code"] == "not_found"
    latest = get(version + "/forecast/latest", {"horizon_minutes": 30, "task_duration_minutes": 5})
    current = latest["forecast"]
    assert current and len(current["points"]) == 30
    if latest["quiet_window"] is not None:
        assert latest["quiet_window"]["duration_minutes"] == 5
        assert latest["quiet_window"]["mean_predicted_tps"] <= current["run"]["threshold_tps"]
    if current["alert"] is not None:
        assert current["alert"]["peak_tps"] > current["run"]["threshold_tps"]
    assert get(
        version + "/forecast/latest", {"horizon_minutes": 15, "task_duration_minutes": 16}, 422,
    )["code"] == "invalid_input"
    archive = get(version + "/forecasts")["runs"]
    assert archive
    path = version + f"/forecasts/{current['run']['run_id']}"
    archived15 = get(path, {"horizon_minutes": 15})
    archived30 = get(path, {"horizon_minutes": 30})
    assert archived30["run"] == archived15["run"] == current["run"]
    assert [point["predicted_tps"] for point in archived30["points"]] == [
        point["predicted_tps"] for point in current["points"]
    ]
    assert [point["target_at"] for point in archived30["points"][:15]] == [
        point["target_at"] for point in archived15["points"]
    ]
    print(f"HTTP checks passed: {len(history['database_points'])} minutes, 15/30 points, {len(queries)} queries")


if __name__ == "__main__":
    main()
