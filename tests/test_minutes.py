import unittest
from datetime import UTC, datetime, timedelta

from pg_load_forecast.collector.minutes import aggregate


START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(minutes=1)
KEY = (100, 200, 300, True)


def at(seconds):
    return START + timedelta(seconds=seconds)


def calculate(database=(), statements=(), bgwriter=(), *, suspect_tps=100):
    rows = aggregate((database, statements, bgwriter), END, END, 15, suspect_tps)
    return rows[0][0], rows[1], rows[2][0]


class MinuteAggregationTest(unittest.TestCase):
    def test_irregular_and_crossing_intervals(self):
        database = [
            (at(t), (100, None, (10 * (t + 5), 0, 2 * (t + 5), 4 * (t + 5))))
            for t in (-5, 3, 14, 28, 42, 53, 65)
        ]
        cluster = [(time, ("local", START, values[:3])) for time, (_, _, values) in database]
        metric, _, background = calculate(database, bgwriter=cluster)
        self.assertEqual(metric[2:7], (60, "ok", 10, 120, 240))
        self.assertEqual(background[1:5], (60, "ok", 600, 0))

    def test_idle_missing_partial_and_suspect_are_distinct(self):
        idle = [(at(t), (100, None, (0, 0, 0, 0))) for t in range(0, 61, 10)]
        self.assertEqual(calculate(idle)[0][3:5], ("ok", 0))
        self.assertEqual(calculate(idle[:1] + idle[-1:])[0][3:5], ("missing", None))
        self.assertEqual(calculate(idle[1:])[0][3:5], ("partial", None))
        self.assertEqual(calculate(idle[:3] + [(at(30), None)] + idle[4:])[0][3:5], ("partial", None))
        peak = [(at(t), (100, None, (120 * t, 0, 0, 0))) for t in range(0, 61, 10)]
        self.assertEqual(calculate(peak)[0][3:5], ("suspect", 120))

    def test_reset_by_counter_timestamp_or_database_identity(self):
        first = (at(0), (100, None, (100, 0, 0, 0)))
        alternatives = (
            (100, None, (0, 0, 0, 0)),
            (100, START, (110, 0, 0, 0)),
            (101, None, (110, 0, 0, 0)),
        )
        for after in alternatives:
            with self.subTest(after=after):
                self.assertEqual(calculate([first, (at(10), after)])[0][3:5], ("reset", None))

    def test_weighted_query_time_and_generation(self):
        other_key = (100, 200, 301, True)
        statements = [
            (at(t), (100, {KEY: (START, (t, 5 * t, 0)), other_key: (START, (2 * t, 2 * t, 0))}))
            for t in range(0, 61, 10)
        ]
        metric, queries, _ = calculate(statements=statements)
        self.assertAlmostEqual(metric[7], 420 / 180)
        self.assertEqual(metric[8], "ok")
        self.assertEqual({row[3]: row[5] for row in queries}, {300: 60, 301: 120})

        reset = [(at(0), statements[0][1]), (at(10), (100, {KEY: (at(10), (10, 30, 0))}))]
        metric, queries, _ = calculate(statements=reset)
        self.assertEqual(metric[7:9], (None, "reset"))
        self.assertEqual(queries, [])

    def test_query_coverage_rounding_cannot_exceed_sixty_seconds(self):
        offsets = (0, 11610656, 24226795, 36455316, 47997665, 60000000)
        statements = [
            (START + timedelta(microseconds=offset), (100, {KEY: (START, (index, index, 0))}))
            for index, offset in enumerate(offsets)
        ]
        metric, queries, _ = calculate(statements=statements)
        self.assertEqual(metric[8], "ok")
        self.assertEqual(queries[0][-1], 60)


if __name__ == "__main__":
    unittest.main()
