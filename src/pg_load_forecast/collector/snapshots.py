import psycopg


DB_SQL = """
    SELECT datid, xact_commit, xact_rollback, blks_read, temp_bytes, stats_reset
    FROM pg_catalog.pg_stat_database WHERE datid = %s
"""
STATEMENTS_SQL = """
    SELECT dbid, userid, queryid, toplevel, calls, total_exec_time, rows, stats_since
    FROM public.pg_stat_statements
    WHERE dbid = %s AND queryid IS NOT NULL
      AND userid NOT IN (
          SELECT oid FROM pg_catalog.pg_roles
          WHERE rolname IN ('collector', 'scheduler', 'forecast_trainer', 'api_reader', 'postgres')
      )
"""
BGWRITER_SQL = """
    SELECT buffers_clean, maxwritten_clean, buffers_alloc, stats_reset
    FROM pg_catalog.pg_stat_bgwriter
"""


def read_source(conn, query, params=(), single=False):
    read_at = conn.execute("SELECT clock_timestamp()").fetchone()[0]
    try:
        with conn.transaction():
            result = conn.execute(query, params)
            rows = result.fetchone() if single else result.fetchall()
    except psycopg.Error:
        return "error", read_at, None
    return ("error" if rows is None else "ok"), read_at, rows


def save_state(conn, source, cluster, observed_at, readings, errors):
    db, statements, bgwriter = readings
    success = observed_at if not errors else None
    conn.execute(
        """
        INSERT INTO monitor.monitor_state AS state (
            source_id, cluster_id, last_attempt_at, last_success_at,
            db_status, db_last_success_at, statements_status, statements_last_success_at,
            bgwriter_status, bgwriter_last_success_at, updated_at, error_code
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp(), %s)
        ON CONFLICT (source_id) DO UPDATE SET
            cluster_id = excluded.cluster_id,
            last_attempt_at = excluded.last_attempt_at,
            last_success_at = coalesce(excluded.last_success_at, state.last_success_at),
            db_status = excluded.db_status,
            db_last_success_at = coalesce(excluded.db_last_success_at, state.db_last_success_at),
            statements_status = excluded.statements_status,
            statements_last_success_at = coalesce(excluded.statements_last_success_at, state.statements_last_success_at),
            bgwriter_status = excluded.bgwriter_status,
            bgwriter_last_success_at = coalesce(excluded.bgwriter_last_success_at, state.bgwriter_last_success_at),
            updated_at = excluded.updated_at,
            error_code = excluded.error_code
        """,
        (
            source, cluster, observed_at, success,
            db[0], db[1] if db[0] == "ok" else None,
            statements[0], statements[1] if statements[0] == "ok" else None,
            bgwriter[0], bgwriter[1] if bgwriter[0] == "ok" else None,
            errors[0] if errors else None,
        ),
    )


def collect(conn, source, target, cluster, poll_key):
    with conn.transaction():
        conn.execute("SET LOCAL stats_fetch_consistency = 'none'")
        # The lock keeps state and raw snapshots in collection order for each source.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 791756417))", (source,))
        existing = conn.execute(
            """SELECT snapshot_id, db_status, statements_status, bgwriter_status
               FROM monitor.snapshot_batches WHERE source_id = %s AND poll_key = %s""",
            (source, poll_key),
        ).fetchone()
        names = ("database_unavailable", "statements_unavailable", "bgwriter_unavailable")
        if existing:
            return existing[0], [name for name, status in zip(names, existing[1:]) if status != "ok"]

        target_row = conn.execute("SELECT oid FROM pg_catalog.pg_database WHERE datname = %s", (target,)).fetchone()
        datid = target_row[0] if target_row else None
        db = read_source(conn, DB_SQL, (datid,), single=True)
        statements = read_source(conn, STATEMENTS_SQL, (datid,)) if datid is not None else ("error", db[1], None)
        bgwriter = read_source(conn, BGWRITER_SQL, single=True)
        observed_at = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        readings = (db, statements, bgwriter)
        errors = [name for name, reading in zip(names, readings) if reading[0] != "ok"]
        snapshot_id = conn.execute(
            """
            INSERT INTO monitor.snapshot_batches (
                source_id, poll_key, observed_at, datid, db_status, db_read_at,
                statements_status, statements_read_at, bgwriter_status, bgwriter_read_at, error_code
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING snapshot_id
            """,
            (source, poll_key, observed_at, datid, *db[:2], *statements[:2], *bgwriter[:2], errors[0] if errors else None),
        ).fetchone()[0]
        if db[2] is not None:
            conn.execute(
                """INSERT INTO monitor.db_stat_snapshots
                       (snapshot_id, datid, xact_commit, xact_rollback, blks_read, temp_bytes, stats_reset)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (snapshot_id, *db[2]),
            )
        if statements[2]:
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO monitor.statement_snapshots
                           (snapshot_id, dbid, userid, queryid, toplevel, calls, total_exec_time, rows, stats_since)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    [(snapshot_id, *statement) for statement in statements[2]],
                )
        if bgwriter[2] is not None:
            conn.execute(
                """INSERT INTO monitor.bgwriter_snapshots
                       (snapshot_id, cluster_id, buffers_clean, maxwritten_clean, buffers_alloc, stats_reset)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (snapshot_id, cluster, *bgwriter[2]),
            )
        save_state(conn, source, cluster, observed_at, readings, errors)
        return snapshot_id, errors
