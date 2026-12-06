import unittest
from datetime import UTC, datetime, timedelta

from benchmarks.alert_scores import Warning, score_alerts
from benchmarks.evaluate import MODELS, Observation, Replay, accuracy, compatible_window
from pg_load_forecast.forecasting.events import Episode


START = datetime(2026, 1, 1, tzinfo=UTC)


def at(minutes):
    return START + timedelta(minutes=minutes)


class EvaluationTest(unittest.TestCase):
    def test_history_stops_at_unavailable_future_and_database_recreation(self):
        observations = {
            at(0): Observation(at(0), at(0), 2, True, "1"),
            at(1): Observation(at(1), at(3), 3, True, "1"),
            at(2): Observation(at(2), at(2), 4, True, "1"),
            at(3): Observation(at(3), at(3), 5, True, "2"),
        }
        self.assertEqual([row.actual for row in compatible_window(observations, at(2), at(2.5), 4)], [4])
        self.assertEqual([row.actual for row in compatible_window(observations, at(3), at(3), 4)], [5])
        self.assertEqual([row.actual for row in compatible_window(observations, at(2), at(3), 4)], [2, 3, 4])

    def test_accuracy_uses_common_valid_pairs_and_keeps_model_coverage(self):
        observations = {
            at(2): Observation(at(2), at(2), 6, True, "1"),
            at(3): Observation(at(3), at(3), 40, True, "1"),
        }
        complete = dict.fromkeys(MODELS, [10.0])
        incomplete = complete | {"arima": None}
        curves = [Replay(at(1), at(1), complete, {}), Replay(at(2), at(2), incomplete, {"arima": "insufficient_history"})]
        metrics, _, _ = accuracy(curves, observations, "test", 1, at(3))
        for row in metrics:
            self.assertEqual(row["common_pairs"], 1)
            self.assertEqual(row["mae_tps"], 4)
            self.assertEqual(row["available_pairs"], 1 if row["model"] == "arima" else 2)

    def test_duplicate_warning_counts_once_and_late_warning_does_not_match(self):
        events = [Episode(at(10), at(12)), Episode(at(25), at(29))]
        warnings = [
            Warning(at(2), at(11), at(11), at(15)),
            Warning(at(3), at(12), at(12), at(17)),
            Warning(at(26), at(26), at(26), at(30)),
        ]
        metrics, rows = score_alerts(warnings, events, tolerance_minutes=5)
        self.assertEqual(metrics["true_positive"], 1)
        self.assertEqual(metrics["missed"], 1)
        self.assertEqual(metrics["false_warnings"], 1)
        self.assertEqual(metrics["median_lead_minutes"], 8)
        self.assertEqual([row["outcome"] for row in rows], ["matched", "false_warning", "missed"])


if __name__ == "__main__":
    unittest.main()
