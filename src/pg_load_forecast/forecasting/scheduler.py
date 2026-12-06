from dataclasses import dataclass
from datetime import timedelta
from math import isfinite

import psycopg


@dataclass(frozen=True)
class Rules:
    threshold: float
    min_exceedance: int
    merge_gap: int


def set_attempt(conn, source, error):
    conn.execute(
        """UPDATE monitor.monitor_state
           SET forecast_attempt_at = clock_timestamp(), forecast_error_code = %s
           WHERE source_id = %s""",
        (error, source),
    )


def resolve_origin(conn, source, requested_origin, max_age):
    result = conn.execute(
        """
        SELECT minute_end, clock_timestamp() FROM monitor.metric_minutes
        WHERE source_id = %s AND ready_at <= statement_timestamp()
          AND (%s::timestamptz IS NULL OR minute_end = %s)
        ORDER BY minute_end DESC LIMIT 1
        """,
        (source, requested_origin, requested_origin),
    ).fetchone()
    if result is None:
        return None, "insufficient_history"
    origin, now = result
    if requested_origin is None and now - origin > timedelta(seconds=max_age):
        return None, "origin_stale"
    return origin, None


def forecast_points(conn, source, origin, model_id, steps):
    try:
        with conn.transaction():
            points = conn.execute(
                "SELECT step_minutes, predicted_tps FROM monitor.forecast_tps(%s, %s, %s, %s)",
                (source, origin, model_id, steps),
            ).fetchall()
    except psycopg.Error as error:
        return None, {
            "PGL01": "insufficient_history",
            "PGL02": "model_unavailable",
        }.get(error.sqlstate, "forecast_failed")
    if len(points) != steps or any(
        step != expected or value is None or not isfinite(value) or value < 0
        for expected, (step, value) in enumerate(points, 1)
    ):
        return None, "invalid_forecast"
    return points, None


def publish(conn, source, rules, max_age=120, requested_origin=None, requested_model=None, steps=30):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 791756418))", (source,))
        origin, failure = resolve_origin(conn, source, requested_origin, max_age)
        if failure:
            set_attempt(conn, source, failure)
            return None, failure

        version = conn.execute(
            """
            SELECT model_version_id FROM monitor.model_versions
            WHERE active_from <= %s AND trained_through <= %s
              AND (%s::text IS NULL OR model_version_id = %s)
            ORDER BY active_from DESC, model_version_id DESC LIMIT 1
            """,
            (origin, origin, requested_model, requested_model),
        ).fetchone()
        if version is None:
            set_attempt(conn, source, "model_unavailable")
            return None, "model_unavailable"
        model_id = version[0]

        existing = conn.execute(
            """SELECT run_id FROM monitor.forecast_runs
               WHERE source_id = %s AND origin_at = %s AND model_version_id = %s AND steps = %s""",
            (source, origin, model_id, steps),
        ).fetchone()
        if existing:
            set_attempt(conn, source, None)
            return existing[0], None

        points, failure = forecast_points(conn, source, origin, model_id, steps)
        if failure:
            set_attempt(conn, source, failure)
            return None, failure

        run_id = conn.execute(
            """
            INSERT INTO monitor.forecast_runs (
                source_id, origin_at, model_version_id, steps, issued_at, rule_version,
                threshold_tps, min_exceedance_minutes, merge_gap_minutes
            ) VALUES (%s, %s, %s, %s, clock_timestamp(), 1, %s, %s, %s) RETURNING run_id
            """,
            (source, origin, model_id, steps, rules.threshold, rules.min_exceedance, rules.merge_gap),
        ).fetchone()[0]
        with conn.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO monitor.load_forecast (run_id, step_minutes, target_at, predicted_tps)
                   VALUES (%s, %s, %s, %s)""",
                [(run_id, step, origin + timedelta(minutes=step), value) for step, value in points],
            )
        set_attempt(conn, source, None)
        return run_id, None
