BEGIN;

SET LOCAL ROLE collector;
INSERT INTO monitor.snapshot_batches (
    source_id, poll_key, observed_at, db_status, statements_status, bgwriter_status
) VALUES ('storage-check', '2000-01-01T00:00:00Z', now(), 'error', 'error', 'error')
ON CONFLICT (source_id, poll_key) DO NOTHING;
INSERT INTO monitor.snapshot_batches (
    source_id, poll_key, observed_at, db_status, statements_status, bgwriter_status
) VALUES ('storage-check', '2000-01-01T00:00:00Z', now(), 'error', 'error', 'error')
ON CONFLICT (source_id, poll_key) DO NOTHING;
RESET ROLE;

INSERT INTO monitor.model_versions (
    model_version_id, family, format_version, min_history, trained_through, active_from
) VALUES ('storage-check', 'naive', 1, 1, '-infinity', '-infinity');

SET LOCAL ROLE scheduler;
INSERT INTO monitor.forecast_runs (
    source_id, model_version_id, origin_at, issued_at, steps, rule_version,
    threshold_tps, min_exceedance_minutes, merge_gap_minutes
) VALUES ('storage-check', 'storage-check', '2000-01-01T00:00:00Z', now(), 30, 1, 100, 2, 1)
ON CONFLICT (source_id, origin_at, model_version_id, steps) DO NOTHING;
INSERT INTO monitor.forecast_runs (
    source_id, model_version_id, origin_at, issued_at, steps, rule_version,
    threshold_tps, min_exceedance_minutes, merge_gap_minutes
) VALUES ('storage-check', 'storage-check', '2000-01-01T00:00:00Z', now(), 30, 1, 100, 2, 1)
ON CONFLICT (source_id, origin_at, model_version_id, steps) DO NOTHING;
RESET ROLE;

DO $$
BEGIN
    IF (SELECT count(*) FROM monitor.snapshot_batches WHERE source_id = 'storage-check') <> 1
       OR (SELECT count(*) FROM monitor.forecast_runs WHERE source_id = 'storage-check') <> 1 THEN
        RAISE EXCEPTION 'idempotency check failed';
    END IF;
    IF NOT has_table_privilege('api_reader', 'monitor.load_forecast', 'SELECT')
       OR has_table_privilege('api_reader', 'monitor.load_forecast', 'INSERT, UPDATE, DELETE')
       OR has_table_privilege('api_reader', 'monitor.statement_snapshots', 'SELECT')
       OR has_table_privilege('scheduler', 'monitor.model_versions', 'INSERT, UPDATE, DELETE')
       OR has_table_privilege('collector', 'monitor.forecast_runs', 'INSERT, UPDATE, DELETE')
       OR has_column_privilege('scheduler', 'monitor.monitor_state', 'last_success_at', 'UPDATE')
       OR has_column_privilege('collector', 'monitor.monitor_state', 'forecast_error_code', 'UPDATE')
       OR has_database_privilege('bench', 'monitor', 'CONNECT') THEN
        RAISE EXCEPTION 'role permissions check failed';
    END IF;
END
$$;

ROLLBACK;
