import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from pg_load_forecast.forecasting import comparison


class ComparisonTests(unittest.TestCase):
    def history(self, n):
        start = datetime(2026, 1, 1, tzinfo=UTC)
        return [{"minute_end": start + timedelta(minutes=i), "tps": float(i)} for i in range(n)]

    @patch.object(comparison, "fit_prophet", side_effect=ValueError("bad fit"))
    @patch.object(comparison, "apply_arima", return_value=[2.0] * 30)
    @patch.object(comparison, "fit_arima", return_value={})
    def test_isolates_failure_and_waits_for_sarima_history(self, fit, apply, prophet):
        with self.assertLogs(comparison._logger, level="ERROR"):
            result = comparison.compare(self.history(6), 30)
        self.assertEqual(len(result["naive"]), 30)
        self.assertEqual(result["seasonal_naive"][:5], [1, 2, 3, 4, 5])
        self.assertEqual(result["arima"], [2.0] * 30)
        self.assertIsNone(result["sarima"])
        self.assertIsNone(result["prophet"])
        self.assertEqual(fit.call_count, 1)

    @patch.object(comparison, "fit_prophet", return_value=object())
    @patch.object(comparison, "apply_prophet", return_value=[3.0] * 15)
    @patch.object(comparison, "apply_arima", return_value=[2.0] * 15)
    @patch.object(comparison, "fit_arima", return_value={})
    def test_fits_sarima_with_seasonal_lag_after_three_cycles(self, fit, apply, prophet, fit_prophet):
        result = comparison.compare(self.history(15))
        self.assertEqual(result["sarima"], [2.0] * 15)
        fit.assert_any_call([float(i) for i in range(15)], seasonal_order=(1, 0, 0, 5))


if __name__ == "__main__":
    unittest.main()
