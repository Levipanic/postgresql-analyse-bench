import argparse
import logging
import os
import time
from datetime import UTC, datetime

import psycopg

from .snapshots import collect


def utc_timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("a timezone is required")
    return parsed.astimezone(UTC)


def main():
    parser = argparse.ArgumentParser(description="Collect PostgreSQL statistics snapshots")
    parser.add_argument("--once", action="store_true", help="record a single scheduled sample")
    parser.add_argument("--poll-key", type=utc_timestamp, help="reuse the key of an existing attempt")
    args = parser.parse_args()
    if args.poll_key and not args.once:
        parser.error("--poll-key requires --once")

    source_id = os.environ.get("SOURCE_ID", "workload")
    target = os.environ.get("TARGET_DATABASE", "workload")
    cluster = os.environ.get("CLUSTER_ID", "local")
    interval = int(os.environ.get("POLL_SECONDS", "10"))
    if interval < 1 or not all((source_id, target, cluster)):
        parser.error("source, target and cluster must be set, and POLL_SECONDS must be positive")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    conn = None
    try:
        while True:
            now = time.time()
            poll_key = args.poll_key or datetime.fromtimestamp(int(now) // interval * interval, UTC)
            try:
                if conn is None or conn.closed:
                    conn = psycopg.connect(
                        os.environ.get("MONITOR_DSN", ""),
                        autocommit=True,
                        application_name="activity-collector",
                    )
                snapshot_id, errors = collect(conn, source_id, target, cluster, poll_key)
                if errors:
                    logging.warning("snapshot_id=%s source_errors=%s", snapshot_id, ",".join(errors))
                elif args.once:
                    logging.info("snapshot_id=%s", snapshot_id)
                if args.once:
                    return int(bool(errors))
            except psycopg.Error:
                logging.warning("collector_storage_unavailable")
                if conn is not None:
                    conn.close()
                    conn = None
                if args.once:
                    return 1
            time.sleep(max(0, (int(now) // interval + 1) * interval - time.time()))
    except KeyboardInterrupt:
        return 0
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
