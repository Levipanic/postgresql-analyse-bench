CREATE OR REPLACE FUNCTION monitor.forecast_tps(
    source_id text, origin_at timestamptz, model_version_id text, steps integer
) RETURNS TABLE (step_minutes integer, predicted_tps double precision)
LANGUAGE plpython3u STABLE
SET search_path = pg_catalog, pg_temp
AS $$
import json
import math

if steps is None or not 1 <= steps <= 180 or None in (source_id, origin_at, model_version_id):
    plpy.error("invalid_forecast_arguments", sqlstate="22023")

if "version_003" not in SD:
    SD["version_003"] = plpy.prepare("""
        SELECT family, min_history, format_version, season_minutes, parameters
        FROM monitor.model_versions
        WHERE model_version_id = $1 AND trained_through <= $2 AND active_from <= $2
    """, ["text", "timestamptz"])
    SD["history_003"] = plpy.prepare("""
        SELECT m.tps, m.datid
        FROM generate_series(0, $3 - 1) AS i
        JOIN monitor.metric_minutes m
          ON m.minute_end = $2 - i * interval '1 minute'
        WHERE m.source_id = $1 AND m.quality = 'ok' AND m.ready_at <= statement_timestamp()
        ORDER BY m.minute_end
    """, ["text", "timestamptz", "integer"])

versions = plpy.execute(SD["version_003"], [model_version_id, origin_at])
if not versions or versions[0]["format_version"] != 1:
    plpy.error("model_unavailable_at_origin", sqlstate="PGL02")
version = versions[0]
family = version["family"]
minimum = version["min_history"]
history = plpy.execute(SD["history_003"], [source_id, origin_at, minimum])
if len(history) != minimum or len({row["datid"] for row in history}) != 1:
    plpy.error("insufficient_history", sqlstate="PGL01")
values = [row["tps"] for row in history]

if family == "naive":
    prediction = [values[-1]] * steps
elif family == "seasonal_naive":
    period = version["season_minutes"]
    if period is None or period < 1 or len(values) < period:
        plpy.error("insufficient_history", sqlstate="PGL01")
    cycle = values[-period:]
    prediction = [cycle[index % period] for index in range(steps)]
elif family in ("arima", "sarima"):
    from statsmodels.tsa.statespace.sarimax import SARIMAX

    config = json.loads(version["parameters"])
    model = SARIMAX(
        values, order=tuple(config["order"]), seasonal_order=tuple(config["seasonal_order"]), trend="c",
    )
    prediction = model.filter(config["params"]).forecast(steps)
else:
    plpy.error("model_unavailable_at_origin", sqlstate="PGL02")
if not all(math.isfinite(value) for value in prediction):
    plpy.error("invalid_forecast", sqlstate="22003")
return [(i, max(0.0, float(value))) for i, value in enumerate(prediction, 1)]
$$;
