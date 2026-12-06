from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from math import isclose


MINUTE = timedelta(minutes=1)
EPSILON = 1e-6


def minute_floor(timestamp):
    return timestamp.replace(second=0, microsecond=0)


def overlaps(left, right, first_end, last_end):
    end = max(first_end, minute_floor(left) + MINUTE)
    while end <= last_end and end - MINUTE < right:
        seconds = (min(right, end) - max(left, end - MINUTE)).total_seconds()
        if seconds > 0:
            yield end, seconds
        end += MINUTE


@dataclass
class CounterBucket:
    coverage: float = 0
    totals: list = field(default_factory=list)
    reset: bool = False
    identity: int | None = None

    def add(self, delta, seconds, duration):
        if not self.totals:
            self.totals = [0.0] * len(delta)
        for index, value in enumerate(delta):
            self.totals[index] += value * (seconds / duration)
        self.coverage += seconds

    @property
    def quality(self):
        if self.reset:
            return "reset"
        if isclose(self.coverage, 60, abs_tol=EPSILON):
            return "ok"
        return "partial" if self.coverage else "missing"


def deltas(before, after):
    result = [right - left for left, right in zip(before, after, strict=True)]
    return None if any(value < 0 for value in result) else result


def counter_minutes(readings, first_end, last_end, max_gap):
    """Readings carry (time, (identity, generation, counters)) or a missing payload."""
    buckets = defaultdict(CounterBucket)
    for (left, previous), (right, current) in zip(readings, readings[1:]):
        duration = (right - left).total_seconds()
        if not previous or not current or not 0 < duration <= max_gap:
            continue
        delta = deltas(previous[2], current[2]) if previous[:2] == current[:2] else None
        for end, seconds in overlaps(left, right, first_end, last_end):
            bucket = buckets[end]
            bucket.identity = current[0]
            if delta is None:
                bucket.reset = True
            else:
                bucket.add(delta, seconds, duration)
    return buckets


def statement_minutes(readings, first_end, last_end, max_gap):
    totals = defaultdict(CounterBucket)
    per_minute = defaultdict(lambda: defaultdict(CounterBucket))
    for (left, previous), (right, current) in zip(readings, readings[1:]):
        duration = (right - left).total_seconds()
        if previous is None or current is None or not 0 < duration <= max_gap:
            continue
        before_datid, before_queries = previous
        after_datid, after_queries = current
        shared = before_queries.keys() & after_queries.keys()
        increments = {}
        for key in shared:
            before_since, before_counters = before_queries[key]
            after_since, after_counters = after_queries[key]
            increments[key] = deltas(before_counters, after_counters) if before_since == after_since else None
        for end, seconds in overlaps(left, right, first_end, last_end):
            minute_total = totals[end]
            if before_datid != after_datid:
                minute_total.reset = True
                continue
            minute_total.coverage += seconds
            for key, delta in increments.items():
                if delta is None:
                    minute_total.reset = True
                    continue
                per_minute[end][key].add(delta, seconds, duration)
    return totals, per_minute


def aggregate(readings, first_end, last_end, max_gap, suspect_tps):
    db = counter_minutes(readings[0], first_end, last_end, max_gap)
    statements, statements_by_minute = statement_minutes(readings[1], first_end, last_end, max_gap)
    bgwriter = counter_minutes(readings[2], first_end, last_end, max_gap)
    metric_rows, statement_rows, cluster_rows = [], [], []

    end = first_end
    while end <= last_end:
        bucket = db[end]
        quality = bucket.quality
        tps, blocks, temporary = None, None, None
        if quality == "ok":
            commits, rollbacks, blocks, temporary = bucket.totals
            tps = (commits + rollbacks) / bucket.coverage
            if tps > suspect_tps:
                quality = "suspect"

        calls, total_time = 0, 0
        for key, execution in statements_by_minute[end].items():
            query_calls, query_time, query_rows = execution.totals
            calls += query_calls
            total_time += query_time
            if any(execution.totals):
                statement_rows.append((end, *key, query_calls, query_time, query_rows, min(60, execution.coverage)))

        metric_rows.append((
            end, bucket.identity, min(60, bucket.coverage), quality, tps, blocks, temporary,
            total_time / calls if calls else None, statements[end].quality,
        ))
        cluster = bgwriter[end]
        cluster_values = cluster.totals if cluster.quality == "ok" else (None, None, None)
        cluster_rows.append((end, min(60, cluster.coverage), cluster.quality, *cluster_values))
        end += MINUTE

    return metric_rows, statement_rows, cluster_rows
