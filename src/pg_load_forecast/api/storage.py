import os
from contextlib import contextmanager
from datetime import timedelta

import psycopg
from psycopg.rows import dict_row


SOURCE_NAMES = (
    ("pg_stat_database", "db"),
    ("pg_stat_statements", "statements"),
    ("pg_stat_bgwriter", "bgwriter"),
)
RUN_SELECT = """
    SELECT r.run_id, r.origin_at, r.issued_at, r.model_version_id, r.steps, r.threshold_tps,
           r.rule_version, r.min_exceedance_minutes, r.merge_gap_minutes, v.family AS model
    FROM monitor.forecast_runs r
    JOIN monitor.model_versions v USING (model_version_id)
    WHERE r.source_id = %s
"""
SOURCE = os.environ.get("SOURCE_ID", "workload")
CLUSTER = os.environ.get("CLUSTER_ID", "local")
SNAPSHOT_AGE = timedelta(seconds=int(os.environ.get("SNAPSHOT_STALE_SECONDS", "30")))
FORECAST_AGE = timedelta(seconds=int(os.environ.get("FORECAST_STALE_SECONDS", "120")))


@contextmanager
def reading():
    with psycopg.connect(
        os.environ.get("MONITOR_DSN", ""),
        row_factory=dict_row,
        application_name="activity-api",
        connect_timeout=5,
    ) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        yield conn


def source_state(conn):
    return conn.execute(
        "SELECT * FROM monitor.monitor_state WHERE source_id = %s", (SOURCE,),
    ).fetchone()


def source_details(state, now, storage_available=True):
    sources = []
    for name, prefix in SOURCE_NAMES:
        last = state[f"{prefix}_last_success_at"] if state else None
        code = None
        current = "unknown"
        if not storage_available:
            current, code = "unavailable", "storage_unavailable"
        elif state and state[f"{prefix}_status"] == "error":
            current, code = "unavailable", "source_unavailable"
        elif last and now - last > SNAPSHOT_AGE:
            current, code = "unavailable", "snapshot_stale"
        elif last:
            current = "ready"
        sources.append({"name": name, "state": current, "last_success_at": last, "error_code": code})
    return sources


def forecast_state(state, run, now):
    last = state["last_success_at"] if state else None
    if last is None or now - last > SNAPSHOT_AGE or any(
        state[f"{prefix}_status"] != "ok" for _, prefix in SOURCE_NAMES
    ):
        return "stale" if run else "unavailable"
    if run:
        expired = now - run["issued_at"] > FORECAST_AGE
        far_behind = now >= run["origin_at"] + timedelta(minutes=run["steps"])
        return "stale" if expired or far_behind else "ready"
    return "warming_up" if state["forecast_error_code"] in (None, "insufficient_history") else "unavailable"


def history(conn, start, end):
    database = conn.execute(
        """
        SELECT minute_end, tps, blocks_read, temp_bytes, statement_avg_ms,
               covered_seconds AS coverage_seconds, quality = 'suspect' AS suspect,
               CASE WHEN quality = 'suspect' THEN 'ok' ELSE quality::text END AS quality
        FROM monitor.metric_minutes
        WHERE source_id = %s AND minute_end >= %s AND minute_end < %s
        ORDER BY minute_end
        """,
        (SOURCE, start, end),
    ).fetchall()
    cluster = conn.execute(
        """
        SELECT minute_end, buffers_clean, maxwritten_clean, buffers_alloc,
               covered_seconds AS coverage_seconds, quality
        FROM monitor.bgwriter_minutes
        WHERE cluster_id = %s AND minute_end >= %s AND minute_end < %s
        ORDER BY minute_end
        """,
        (CLUSTER, start, end),
    ).fetchall()
    return {"database_points": database, "cluster_points": cluster}


def latest(conn):
    return conn.execute(
        RUN_SELECT + " AND r.steps = 30 ORDER BY r.origin_at DESC, r.issued_at DESC, r.run_id DESC LIMIT 1",
        (SOURCE,),
    ).fetchone()


def comparison_history(conn, limit):
    rows = conn.execute(
        """
        SELECT minute_end, tps, quality, datid
        FROM monitor.metric_minutes
        WHERE source_id = %s AND ready_at <= statement_timestamp()
          AND minute_end > statement_timestamp() - make_interval(mins => %s)
        ORDER BY minute_end DESC LIMIT %s
        """,
        (SOURCE, limit + 3, limit),
    ).fetchall()
    if not rows:
        return []
    result = []
    latest_end = rows[0]["minute_end"]
    for index, row in enumerate(rows):
        if (row["quality"] != "ok" or row["tps"] is None or row["datid"] != rows[0]["datid"]
                or row["minute_end"] != latest_end - timedelta(minutes=index)):
            break
        result.append(row)
    return result[::-1]


def archive(conn, before, limit):
    return conn.execute(
        RUN_SELECT + """ AND (%s::timestamptz IS NULL OR r.issued_at < %s)
                         ORDER BY r.issued_at DESC, r.run_id DESC LIMIT %s""",
        (SOURCE, before, before, limit),
    ).fetchall()


def archived(conn, run_id):
    return conn.execute(RUN_SELECT + " AND r.run_id = %s", (SOURCE, run_id)).fetchone()


def points(conn, run, horizon):
    return conn.execute(
        """
        SELECT f.step_minutes, f.target_at, f.predicted_tps, m.tps AS actual_tps
        FROM monitor.load_forecast f
        LEFT JOIN monitor.metric_minutes m
          ON m.source_id = %s AND m.minute_end = f.target_at AND m.quality IN ('ok', 'suspect')
        WHERE f.run_id = %s AND f.step_minutes <= %s
        ORDER BY f.step_minutes
        """,
        (SOURCE, run["run_id"], horizon),
    ).fetchall()


def top_queries(conn, start, end, limit):
    return conn.execute(
        """
        SELECT queryid::text AS query_id, userid::text AS user_id, toplevel,
               sum(calls) AS calls, sum(total_exec_time) AS total_exec_ms,
               sum(total_exec_time) / nullif(sum(calls), 0) AS mean_exec_ms
        FROM monitor.statement_minutes
        WHERE source_id = %s AND minute_end >= %s AND minute_end < %s
        GROUP BY dbid, userid, queryid, toplevel
        ORDER BY sum(total_exec_time) DESC, dbid, userid, queryid, toplevel
        LIMIT %s
        """,
        (SOURCE, start, end, limit),
    ).fetchall()
