SET LOCAL search_path = monitor, pg_catalog;

REVOKE ALL ON SCHEMA monitor FROM PUBLIC;
GRANT USAGE ON SCHEMA monitor TO collector, scheduler, forecast_trainer, api_reader;

CREATE TYPE source_status AS ENUM ('ok', 'error', 'unknown');
CREATE TYPE minute_quality AS ENUM ('ok', 'partial', 'missing', 'reset', 'suspect');

CREATE TABLE snapshot_batches (
    snapshot_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id text NOT NULL CHECK (source_id <> ''),
    poll_key timestamptz NOT NULL,
    observed_at timestamptz NOT NULL,
    datid oid,
    db_status source_status NOT NULL,
    db_read_at timestamptz,
    statements_status source_status NOT NULL,
    statements_read_at timestamptz,
    bgwriter_status source_status NOT NULL,
    bgwriter_read_at timestamptz,
    error_code text,
    UNIQUE (source_id, poll_key)
);

CREATE INDEX snapshot_batches_source_time ON snapshot_batches (source_id, observed_at);

CREATE TABLE db_stat_snapshots (
    snapshot_id bigint PRIMARY KEY REFERENCES snapshot_batches,
    datid oid NOT NULL,
    xact_commit bigint NOT NULL CHECK (xact_commit >= 0),
    xact_rollback bigint NOT NULL CHECK (xact_rollback >= 0),
    blks_read bigint NOT NULL CHECK (blks_read >= 0),
    temp_bytes bigint NOT NULL CHECK (temp_bytes >= 0),
    stats_reset timestamptz
);

CREATE TABLE statement_snapshots (
    snapshot_id bigint NOT NULL REFERENCES snapshot_batches,
    dbid oid NOT NULL,
    userid oid NOT NULL,
    queryid bigint NOT NULL,
    toplevel boolean NOT NULL,
    calls bigint NOT NULL CHECK (calls >= 0),
    total_exec_time double precision NOT NULL CHECK (total_exec_time >= 0 AND total_exec_time < 'Infinity'),
    rows bigint NOT NULL CHECK (rows >= 0),
    stats_since timestamptz NOT NULL,
    PRIMARY KEY (snapshot_id, dbid, userid, queryid, toplevel)
);

CREATE TABLE bgwriter_snapshots (
    snapshot_id bigint PRIMARY KEY REFERENCES snapshot_batches,
    cluster_id text NOT NULL,
    buffers_clean bigint NOT NULL CHECK (buffers_clean >= 0),
    maxwritten_clean bigint NOT NULL CHECK (maxwritten_clean >= 0),
    buffers_alloc bigint NOT NULL CHECK (buffers_alloc >= 0),
    stats_reset timestamptz NOT NULL
);

CREATE TABLE metric_minutes (
    source_id text NOT NULL,
    minute_end timestamptz NOT NULL,
    datid oid,
    ready_at timestamptz NOT NULL CHECK (ready_at >= minute_end),
    covered_seconds double precision NOT NULL CHECK (covered_seconds BETWEEN 0 AND 60),
    quality minute_quality NOT NULL,
    tps double precision CHECK (tps >= 0 AND tps < 'Infinity'),
    blocks_read double precision CHECK (blocks_read >= 0 AND blocks_read < 'Infinity'),
    temp_bytes double precision CHECK (temp_bytes >= 0 AND temp_bytes < 'Infinity'),
    statement_avg_ms double precision CHECK (statement_avg_ms >= 0 AND statement_avg_ms < 'Infinity'),
    statements_quality minute_quality NOT NULL,
    PRIMARY KEY (source_id, minute_end),
    CHECK ((quality IN ('ok', 'suspect')) = (tps IS NOT NULL))
);

CREATE TABLE statement_minutes (
    source_id text NOT NULL,
    minute_end timestamptz NOT NULL,
    dbid oid NOT NULL,
    userid oid NOT NULL,
    queryid bigint NOT NULL,
    toplevel boolean NOT NULL,
    calls double precision NOT NULL CHECK (calls >= 0 AND calls < 'Infinity'),
    total_exec_time double precision NOT NULL CHECK (total_exec_time >= 0 AND total_exec_time < 'Infinity'),
    rows double precision NOT NULL CHECK (rows >= 0 AND rows < 'Infinity'),
    covered_seconds double precision NOT NULL CHECK (covered_seconds BETWEEN 0 AND 60),
    PRIMARY KEY (source_id, minute_end, dbid, userid, queryid, toplevel),
    FOREIGN KEY (source_id, minute_end) REFERENCES metric_minutes
);

CREATE TABLE bgwriter_minutes (
    cluster_id text NOT NULL,
    minute_end timestamptz NOT NULL,
    covered_seconds double precision NOT NULL CHECK (covered_seconds BETWEEN 0 AND 60),
    quality minute_quality NOT NULL,
    buffers_clean double precision CHECK (buffers_clean >= 0 AND buffers_clean < 'Infinity'),
    maxwritten_clean double precision CHECK (maxwritten_clean >= 0 AND maxwritten_clean < 'Infinity'),
    buffers_alloc double precision CHECK (buffers_alloc >= 0 AND buffers_alloc < 'Infinity'),
    PRIMARY KEY (cluster_id, minute_end)
);

CREATE TABLE monitor_state (
    source_id text PRIMARY KEY,
    cluster_id text NOT NULL,
    last_attempt_at timestamptz NOT NULL,
    last_success_at timestamptz,
    db_status source_status NOT NULL,
    db_last_success_at timestamptz,
    statements_status source_status NOT NULL,
    statements_last_success_at timestamptz,
    bgwriter_status source_status NOT NULL,
    bgwriter_last_success_at timestamptz,
    updated_at timestamptz NOT NULL,
    error_code text,
    forecast_attempt_at timestamptz,
    forecast_error_code text
);

CREATE TABLE model_versions (
    model_version_id text PRIMARY KEY,
    family text NOT NULL CHECK (family IN ('naive', 'seasonal_naive', 'arima', 'sarima', 'prophet', 'lstm')),
    parameters jsonb NOT NULL DEFAULT '{}',
    artifact_uri text,
    format_version integer NOT NULL CHECK (format_version > 0),
    min_history integer NOT NULL CHECK (min_history > 0),
    season_minutes integer CHECK (season_minutes > 0),
    trained_through timestamptz NOT NULL,
    active_from timestamptz NOT NULL,
    environment jsonb NOT NULL DEFAULT '{}',
    CHECK (active_from >= trained_through)
);

CREATE TABLE forecast_runs (
    run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id text NOT NULL,
    model_version_id text NOT NULL REFERENCES model_versions,
    origin_at timestamptz NOT NULL,
    issued_at timestamptz NOT NULL CHECK (issued_at >= origin_at),
    steps integer NOT NULL CHECK (steps BETWEEN 1 AND 180),
    rule_version integer NOT NULL CHECK (rule_version > 0),
    threshold_tps double precision NOT NULL CHECK (threshold_tps >= 0 AND threshold_tps < 'Infinity'),
    min_exceedance_minutes integer NOT NULL CHECK (min_exceedance_minutes BETWEEN 1 AND 180),
    merge_gap_minutes integer NOT NULL CHECK (merge_gap_minutes BETWEEN 0 AND 180),
    UNIQUE (source_id, origin_at, model_version_id, steps)
);

CREATE INDEX forecast_runs_source_time ON forecast_runs (source_id, origin_at DESC, issued_at DESC);
CREATE INDEX forecast_runs_source_archive ON forecast_runs (source_id, issued_at DESC, run_id);

CREATE TABLE load_forecast (
    run_id uuid NOT NULL REFERENCES forecast_runs,
    step_minutes integer NOT NULL CHECK (step_minutes BETWEEN 1 AND 180),
    target_at timestamptz NOT NULL,
    predicted_tps double precision NOT NULL CHECK (predicted_tps >= 0 AND predicted_tps < 'Infinity'),
    PRIMARY KEY (run_id, step_minutes),
    UNIQUE (run_id, target_at)
);

CREATE TABLE experiment_runs (
    experiment_run_id text PRIMARY KEY,
    source_id text NOT NULL,
    parameters jsonb NOT NULL,
    provenance jsonb NOT NULL,
    schema_version text NOT NULL,
    artifacts jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

GRANT SELECT, INSERT ON snapshot_batches, db_stat_snapshots, statement_snapshots,
    bgwriter_snapshots, metric_minutes, statement_minutes, bgwriter_minutes TO collector;
GRANT SELECT ON monitor_state TO collector, scheduler, api_reader;
GRANT INSERT (source_id, cluster_id, last_attempt_at, last_success_at, db_status,
    db_last_success_at, statements_status, statements_last_success_at, bgwriter_status,
    bgwriter_last_success_at, updated_at, error_code),
    UPDATE (cluster_id, last_attempt_at, last_success_at, db_status, db_last_success_at,
    statements_status, statements_last_success_at, bgwriter_status, bgwriter_last_success_at,
    updated_at, error_code) ON monitor_state TO collector;
GRANT UPDATE (forecast_attempt_at, forecast_error_code) ON monitor_state TO scheduler;
GRANT SELECT ON metric_minutes, model_versions TO scheduler, forecast_trainer;
GRANT INSERT ON model_versions, experiment_runs TO forecast_trainer;
GRANT SELECT, INSERT ON forecast_runs, load_forecast TO scheduler;
GRANT SELECT ON metric_minutes, statement_minutes, bgwriter_minutes, model_versions,
    forecast_runs, load_forecast TO api_reader;
