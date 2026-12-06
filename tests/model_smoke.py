"""Compare external models with PostgreSQL on a transactional test series."""

from datetime import UTC, datetime, timedelta
from math import isclose, sin

import psycopg
from psycopg.types.json import Jsonb

from pg_load_forecast.forecasting.methods import (
    apply_arima, apply_prophet, baseline, fit_arima, fit_prophet,
)


def main():
    source = "model-parity-check"
    start = datetime(2000, 1, 1, tzinfo=UTC)
    observations = [
        (start + timedelta(minutes=i), 20 + 0.03 * i + 3 * sin(i * 0.68) + 0.15 * (i % 4))
        for i in range(100)
    ]
    values = [value for _, value in observations]
    sample = values[-40:]
    steps = 30
    parameters = {
        "arima": fit_arima(values[:-40]),
        "sarima": fit_arima(values[:-40], seasonal_order=(1, 0, 0, 10)),
        "seasonal_naive": {},
    }
    expected = {
        "arima": apply_arima(sample, steps, parameters["arima"]),
        "sarima": apply_arima(sample, steps, parameters["sarima"]),
        "seasonal_naive": baseline(sample, steps, 10),
    }
    assert baseline([1, 2, 3], 5) == [3, 3, 3, 3, 3]
    assert baseline([1, 2, 3], 5, 2) == [2, 3, 2, 3, 2]

    with psycopg.connect("", autocommit=True) as conn, conn.transaction(force_rollback=True):
        with conn.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO monitor.metric_minutes
                       (source_id, minute_end, ready_at, datid, covered_seconds, quality, tps, statements_quality)
                   VALUES (%s, %s, %s, 1, 60, 'ok', %s, 'ok')""",
                [(source, time, time, value) for time, value in observations[-40:]],
            )
            cursor.executemany(
                """INSERT INTO monitor.model_versions
                       (model_version_id, family, parameters, format_version, min_history,
                        season_minutes, trained_through, active_from)
                   VALUES (%s, %s, %s, 1, 40, %s, %s, %s)""",
                [
                    (f"parity-{family}", family, Jsonb(config), 10, observations[-41][0], observations[-41][0])
                    for family, config in parameters.items()
                ],
            )
        conn.execute("SET LOCAL ROLE scheduler")
        for family, prediction in expected.items():
            sql = conn.execute(
                "SELECT predicted_tps FROM monitor.forecast_tps(%s, %s, %s, %s)",
                (source, observations[-1][0], f"parity-{family}", steps),
            ).fetchall()
            errors = [abs(value - other[0]) for value, other in zip(prediction, sql, strict=True)]
            assert all(isclose(value, other[0], abs_tol=1e-9, rel_tol=1e-9) for value, other in zip(prediction, sql))
            print(f"{family}: {len(sql)} SQL points; max absolute difference = {max(errors):.3g} TPS")

    prophet = fit_prophet(observations[:-40], seasonal_minutes=10)
    prediction = apply_prophet(prophet, observations[-1][0], steps)
    assert len(prediction) == steps and all(value >= 0 for value in prediction)
    print(f"prophet: {len(prediction)} valid external predictions")


if __name__ == "__main__":
    main()
