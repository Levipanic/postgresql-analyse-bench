BEGIN;
INSERT INTO monitor.metric_minutes (
    source_id, minute_end, ready_at, datid, covered_seconds, quality, tps, statements_quality
)
SELECT 'forecast-check', '2000-01-01T00:00Z'::timestamptz + i * interval '1 minute',
       '2000-01-01T00:00Z'::timestamptz + i * interval '1 minute', 1, 60, 'ok', i, 'ok'
FROM generate_series(0, 3) AS i;
INSERT INTO monitor.model_versions (
    model_version_id, family, format_version, min_history, trained_through, active_from
) VALUES ('future-check', 'naive', 1, 3, '2000-01-01T00:03Z', '2000-01-01T00:03Z');

SET LOCAL ROLE scheduler;
DO $$
BEGIN
    IF NOT (SELECT count(*) = 30 AND min(predicted_tps) = 2 AND max(predicted_tps) = 2
            FROM monitor.forecast_tps('forecast-check', '2000-01-01T00:02Z', 'naive-v1', 30)) THEN
        RAISE EXCEPTION 'future minute leaked into the forecast or steps are missing';
    END IF;
    BEGIN
        PERFORM monitor.forecast_tps('forecast-check', '2000-01-01T00:02Z', 'future-check', 30);
        RAISE EXCEPTION 'model from the future accepted';
    EXCEPTION WHEN SQLSTATE 'PGL02' THEN
        NULL;
    END;
    BEGIN
        PERFORM monitor.forecast_tps('forecast-check', '2000-01-01T00:01Z', 'naive-v1', 30);
        RAISE EXCEPTION 'short history accepted';
    EXCEPTION WHEN SQLSTATE 'PGL01' THEN
        NULL;
    END;
END
$$;
RESET ROLE;

DO $$
BEGIN
    IF has_function_privilege(
        'api_reader', 'monitor.forecast_tps(text, timestamptz, text, integer)', 'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'API role can execute forecasts';
    END IF;
END
$$;
ROLLBACK;
