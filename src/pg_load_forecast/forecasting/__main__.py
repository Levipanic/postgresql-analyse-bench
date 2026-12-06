import argparse
import logging
import os
import time
from datetime import UTC, datetime
from math import isfinite

import psycopg

from .scheduler import Rules, publish


def main():
    parser = argparse.ArgumentParser(description="Publish scheduled SQL forecasts")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--origin", help="ISO 8601 timestamp of a closed minute")
    parser.add_argument("--model-version")
    args = parser.parse_args()
    if (args.origin or args.model_version) and not args.once:
        parser.error("--origin and --model-version require --once")
    origin = None
    if args.origin:
        try:
            origin = datetime.fromisoformat(args.origin)
        except ValueError:
            parser.error("invalid origin")
        if origin.tzinfo is None or origin.second or origin.microsecond:
            parser.error("origin must be a whole minute with a timezone")
        origin = origin.astimezone(UTC)

    source = os.environ.get("SOURCE_ID", "workload")
    interval = int(os.environ.get("SCHEDULER_INTERVAL_SECONDS", "60"))
    max_age = int(os.environ.get("MAX_ORIGIN_AGE_SECONDS", "120"))
    rules = Rules(
        float(os.environ.get("ALERT_THRESHOLD_TPS", "50")),
        int(os.environ.get("MIN_EXCEEDANCE_MINUTES", "2")),
        int(os.environ.get("ALERT_MERGE_GAP_MINUTES", "1")),
    )
    if not (
        source and interval >= 1 and max_age >= interval and isfinite(rules.threshold)
        and rules.threshold >= 0 and 1 <= rules.min_exceedance <= 30 and 0 <= rules.merge_gap <= 30
    ):
        parser.error("invalid scheduler or alert configuration")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        started = time.time()
        try:
            with psycopg.connect(
                os.environ.get("MONITOR_DSN", ""), autocommit=True, application_name="forecast-scheduler",
            ) as conn:
                run_id, failure = publish(conn, source, rules, max_age, origin, args.model_version)
            if run_id is not None:
                logging.info("forecast_run=%s", run_id)
            else:
                logging.info("forecast_state=%s", failure)
            if args.once:
                return int(run_id is None)
        except psycopg.Error:
            logging.warning("forecast_storage_error")
            if args.once:
                return 1
        phase = min(20, interval - 1)
        next_tick = (int(started - phase) // interval + 1) * interval + phase
        time.sleep(max(0, next_tick - time.time()))


if __name__ == "__main__":
    raise SystemExit(main())
