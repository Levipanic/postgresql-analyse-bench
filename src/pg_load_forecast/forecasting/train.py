import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.types.json import Jsonb

from .methods import fit_arima


def training_history(conn, source, cutoff, limit):
    fetched = conn.execute(
        """
        SELECT minute_end, tps, quality, datid
        FROM monitor.metric_minutes
        WHERE source_id = %s AND minute_end <= %s AND ready_at <= statement_timestamp()
        ORDER BY minute_end DESC LIMIT %s
        """,
        (source, cutoff, limit),
    ).fetchall()
    selected = []
    for time, value, quality, datid in fetched:
        if quality != "ok" or (selected and (selected[-1][0] - time != timedelta(minutes=1) or datid != fetched[0][3])):
            break
        selected.append((time, value))
    return selected[::-1]


def main():
    parser = argparse.ArgumentParser(description="Fit and optionally publish forecast parameters")
    parser.add_argument("--model", choices=("naive", "seasonal_naive", "arima", "sarima"), default="arima")
    parser.add_argument("--model-version", required=True)
    parser.add_argument("--through", help="ISO 8601 boundary of the training observations")
    parser.add_argument("--train-minutes", type=int, default=240)
    parser.add_argument("--min-history", type=int, default=15)
    parser.add_argument("--season-minutes", type=int, default=20)
    parser.add_argument("--publish", action="store_true", help="make the model eligible for subsequent scheduled runs")
    args = parser.parse_args()
    try:
        cutoff = datetime.fromisoformat(args.through) if args.through else datetime.now(UTC)
    except ValueError:
        parser.error("invalid training boundary")
    if cutoff.tzinfo is None or not (1 <= args.min_history <= args.train_minutes <= 10080 and 2 <= args.season_minutes <= 1440):
        parser.error("a timezone and valid window sizes are required")

    period = args.season_minutes if args.model in ("seasonal_naive", "sarima") else None
    required = {"naive": 1, "seasonal_naive": period, "arima": 6, "sarima": 2 * (period or 0) + 5}
    minimum = max(args.min_history, required[args.model])
    if minimum > args.train_minutes:
        parser.error("training window is smaller than the model's minimum history")
    source = os.environ.get("SOURCE_ID", "workload")
    parameters = {}
    environment = {"python": sys.version.split()[0]}
    try:
        with psycopg.connect(
            os.environ.get("MONITOR_DSN", ""), autocommit=True, application_name="forecast-trainer",
        ) as conn:
            history = training_history(conn, source, cutoff, args.train_minutes)
            if len(history) < minimum:
                print(f"insufficient_history: have {len(history)} compatible minutes, require {minimum}", file=sys.stderr)
                return 1
            if args.model in ("arima", "sarima"):
                from statsmodels import __version__

                seasonal = (1, 0, 0, period) if period is not None else (0, 0, 0, 0)
                parameters = fit_arima([value for _, value in history], seasonal_order=seasonal)
                environment["statsmodels"] = __version__
            trained_through = history[-1][0]
            if args.publish:
                conn.execute(
                    """
                    INSERT INTO monitor.model_versions (
                        model_version_id, family, parameters, format_version, min_history, season_minutes,
                        trained_through, active_from, environment
                    ) VALUES (%s, %s, %s, 1, %s, %s, %s, clock_timestamp(), %s)
                    """,
                    (
                        args.model_version, args.model, Jsonb(parameters), minimum, period,
                        trained_through, Jsonb(environment),
                    ),
                )
    except psycopg.Error as error:
        print(f"training_storage_error: {error.sqlstate or 'connection_failed'}", file=sys.stderr)
        return 1
    print(json.dumps({
        "model_version_id": args.model_version, "family": args.model,
        "trained_through": trained_through.isoformat(), "training_minutes": len(history),
        "min_history": minimum, "season_minutes": period, "published": args.publish,
        "parameters": parameters, "environment": environment,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
