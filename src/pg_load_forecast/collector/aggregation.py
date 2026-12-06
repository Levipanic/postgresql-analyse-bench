from collections import defaultdict
from datetime import timedelta

from .minutes import MINUTE, aggregate, minute_floor


def load_readings(conn, source, start, end):
    snapshots = conn.execute(
        """
        SELECT b.snapshot_id, b.datid, b.db_read_at, b.statements_read_at, b.bgwriter_read_at,
               b.statements_status, d.xact_commit, d.xact_rollback, d.blks_read, d.temp_bytes,
               d.stats_reset, g.cluster_id, g.buffers_clean, g.maxwritten_clean,
               g.buffers_alloc, g.stats_reset
        FROM monitor.snapshot_batches b
        LEFT JOIN monitor.db_stat_snapshots d USING (snapshot_id)
        LEFT JOIN monitor.bgwriter_snapshots g USING (snapshot_id)
        WHERE b.source_id = %s AND b.observed_at BETWEEN %s AND %s
        ORDER BY b.observed_at, b.snapshot_id
        """,
        (source, start, end),
    ).fetchall()
    statements = defaultdict(dict)
    query_rows = conn.execute(
        """
        SELECT snapshot_id, dbid, userid, queryid, toplevel, stats_since, calls, total_exec_time, rows
        FROM monitor.statement_snapshots WHERE snapshot_id = ANY(%s::bigint[])
        """,
        ([row[0] for row in snapshots],),
    )
    for snapshot_id, dbid, user_id, query_id, top, since, calls, elapsed, rows in query_rows:
        statements[snapshot_id][(dbid, user_id, query_id, top)] = (since, (calls, elapsed, rows))

    database_readings, statement_readings, cluster_readings = [], [], []
    for row in snapshots:
        snapshot_id, datid, db_at, statements_at, bg_at, statements_status = row[:6]
        db = (datid, row[10], row[6:10]) if row[6] is not None else None
        statement = (datid, statements[snapshot_id]) if statements_status == "ok" else None
        cluster = (row[11], row[15], row[12:15]) if row[11] is not None else None
        database_readings.append((db_at, db))
        statement_readings.append((statements_at, statement))
        cluster_readings.append((bg_at, cluster))
    return database_readings, statement_readings, cluster_readings


def close_minutes(conn, source, cluster, max_gap, suspect_tps):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 791756417))", (source,))
        latest = conn.execute(
            """
            SELECT least(db_read_at, statements_read_at, bgwriter_read_at)
            FROM monitor.snapshot_batches WHERE source_id = %s
            ORDER BY observed_at DESC, snapshot_id DESC LIMIT 1
            """,
            (source,),
        ).fetchone()
        if not latest or latest[0] is None:
            return
        last_closed_end = minute_floor(latest[0])
        previous, first_at = conn.execute(
            """
            SELECT (SELECT max(minute_end) FROM monitor.metric_minutes WHERE source_id = %s),
                   (SELECT least(db_read_at, statements_read_at, bgwriter_read_at)
                    FROM monitor.snapshot_batches WHERE source_id = %s
                    ORDER BY observed_at, snapshot_id LIMIT 1)
            """,
            (source, source),
        ).fetchone()
        first_end = (previous or minute_floor(first_at)) + MINUTE
        if first_end > last_closed_end:
            return

        # Catch up bounded batches after a prolonged outage without reprocessing old minutes.
        last_end = min(last_closed_end, first_end + 239 * MINUTE)
        margin = timedelta(seconds=max_gap) + MINUTE
        readings = load_readings(conn, source, first_end - MINUTE - margin, last_end + margin)
        metrics, statements, clusters = aggregate(readings, first_end, last_end, max_gap, suspect_tps)
        ready_at = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        with conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO monitor.metric_minutes (
                    source_id, ready_at, minute_end, datid, covered_seconds, quality, tps,
                    blocks_read, temp_bytes, statement_avg_ms, statements_quality
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (source_id, minute_end) DO NOTHING
                """,
                [(source, ready_at, *row) for row in metrics],
            )
            cursor.executemany(
                """
                INSERT INTO monitor.statement_minutes (
                    source_id, minute_end, dbid, userid, queryid, toplevel, calls,
                    total_exec_time, rows, covered_seconds
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (source_id, minute_end, dbid, userid, queryid, toplevel) DO NOTHING
                """,
                [(source, *row) for row in statements],
            )
            cursor.executemany(
                """
                INSERT INTO monitor.bgwriter_minutes (
                    cluster_id, minute_end, covered_seconds, quality,
                    buffers_clean, maxwritten_clean, buffers_alloc
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cluster_id, minute_end) DO NOTHING
                """,
                [(cluster, *row) for row in clusters],
            )
