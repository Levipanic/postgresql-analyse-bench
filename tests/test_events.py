import unittest
from datetime import UTC, datetime, timedelta

from pg_load_forecast.forecasting.events import Episode, episodes, future_samples, make_alert, quiet_window


START = datetime(2026, 1, 1, tzinfo=UTC)


def at(minutes):
    return START + timedelta(minutes=minutes)


def samples(values):
    return [(at(index), value) for index, value in enumerate(values)]


class EventsTest(unittest.TestCase):
    def test_sustained_threshold_and_first_peak(self):
        values = samples([2, 90, 10, 85, 98, 98, 20])
        alert = make_alert(values, 50, 2, 1)
        self.assertEqual(alert, {
            "threshold_tps": 50, "first_crossing_at": at(3), "peak_at": at(4), "peak_tps": 98,
        })
        self.assertIsNone(make_alert(samples([50, 90, 30]), 50, 2, 1))

    def test_merge_only_known_gap_and_after_minimum_duration(self):
        self.assertEqual(episodes(samples([9, 9, 3, 9, 9, 2, 8]), 4, 2, 1), [Episode(at(0), at(5))])
        self.assertEqual(
            episodes(samples([9, 9, None, 9, 9]), 4, 2, 1),
            [Episode(at(0), at(2)), Episode(at(3), at(5))],
        )

    def test_expired_minutes_are_excluded(self):
        points = [{"target_at": at(index + 1), "predicted_tps": value} for index, value in enumerate([99, 9, 3])]
        self.assertEqual(future_samples(points, at(0.5)), [(at(1), 9), (at(2), 3)])

    def test_quiet_window_is_lowest_mean_then_earliest(self):
        values = samples([2, 2, 8, 1, 2, 8, 1, 2])
        self.assertEqual(quiet_window(values, 3, 2), {
            "start_at": at(3), "end_at": at(5), "duration_minutes": 2, "mean_predicted_tps": 1.5,
        })
        self.assertIsNone(quiet_window(values, 1, 2))
        self.assertIsNone(quiet_window([(at(0), 1), (at(2), 1)], 1, 2))


if __name__ == "__main__":
    unittest.main()
