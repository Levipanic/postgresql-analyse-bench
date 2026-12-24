from datetime import timedelta

from .methods import apply_arima, apply_prophet, baseline, fit_arima, fit_prophet


HORIZON = 15
SEASON = 5
MIN_HISTORY = 6
MAX_HISTORY = 60
MINUTE = timedelta(minutes=1)


def compare(history):
    """Calculate four forecasts from the same chronological TPS observations."""
    origin = history[-1]["minute_end"]
    observations = [(row["minute_end"], row["tps"]) for row in history]
    values = [value for _, value in observations]
    return {
        "naive": baseline(values, HORIZON),
        "seasonal_naive": baseline(values, HORIZON, SEASON),
        "arima": apply_arima(values, HORIZON, fit_arima(values)),
        "prophet": apply_prophet(fit_prophet(observations, seasonal_minutes=SEASON), origin, HORIZON),
    }
