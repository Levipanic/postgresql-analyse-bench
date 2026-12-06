INSERT INTO monitor.model_versions (
    model_version_id, family, format_version, min_history, trained_through, active_from, environment
) VALUES ('naive-v1', 'naive', 1, 3, '-infinity', '-infinity', '{"runtime":"plpython3u"}');

CREATE FUNCTION monitor.forecast_tps(
    source_id text, origin_at timestamptz, model_version_id text, steps integer
) RETURNS TABLE (step_minutes integer, predicted_tps double precision)
LANGUAGE plpython3u STABLE
SET search_path = pg_catalog, pg_temp
AS $$
if steps is None or not 1 <= steps <= 180 or None in (source_id, origin_at, model_version_id):
    plpy.error("invalid_forecast_arguments", sqlstate="22023")

if "version" not in SD:
    SD["version"] = plpy.prepare("""
        SELECT family, min_history, format_version
        FROM monitor.model_versions
        WHERE model_version_id = $1 AND trained_through <= $2 AND active_from <= $2
    """, ["text", "timestamptz"])
    SD["history"] = plpy.prepare("""
        SELECT m.tps, m.datid
        FROM generate_series(0, $3 - 1) AS i
        JOIN monitor.metric_minutes m
          ON m.minute_end = $2 - i * interval '1 minute'
        WHERE m.source_id = $1 AND m.quality = 'ok' AND m.ready_at <= statement_timestamp()
        ORDER BY m.minute_end
    """, ["text", "timestamptz", "integer"])

versions = plpy.execute(SD["version"], [model_version_id, origin_at])
if not versions or versions[0]["format_version"] != 1 or versions[0]["family"] != "naive":
    plpy.error("model_unavailable_at_origin", sqlstate="PGL02")
minimum = versions[0]["min_history"]
history = plpy.execute(SD["history"], [source_id, origin_at, minimum])
if len(history) != minimum or len({row["datid"] for row in history}) != 1:
    plpy.error("insufficient_history", sqlstate="PGL01")
return [(step, history[-1]["tps"]) for step in range(1, steps + 1)]
$$;

REVOKE ALL ON FUNCTION monitor.forecast_tps(text, timestamptz, text, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.forecast_tps(text, timestamptz, text, integer) TO scheduler;
