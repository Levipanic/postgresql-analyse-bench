import logging
from datetime import timedelta

from .methods import apply_arima, apply_prophet, baseline, fit_arima, fit_prophet

HORIZON = 15
SEASON = 5
MIN_HISTORY = 6
MAX_HISTORY = 60
MIN_SARIMA_HISTORY = 15
MINUTE = timedelta(minutes=1)
_logger = logging.getLogger(__name__)


def compare(history, horizon=HORIZON):
    """Fit models on the same history; isolate failures of individual models."""
    origin = history[-1]["minute_end"]
    observations = [(row["minute_end"], row["tps"]) for row in history]
    values = [value for _, value in observations]
    calculators = {
        "naive": lambda: baseline(values, horizon),
        "seasonal_naive": lambda: baseline(values, horizon, SEASON),
        "arima": lambda: apply_arima(values, horizon, fit_arima(values)),
        "sarima": lambda: apply_arima(values, horizon, fit_arima(values, seasonal_order=(1, 0, 0, SEASON))),
        "prophet": lambda: apply_prophet(fit_prophet(observations, seasonal_minutes=SEASON), origin, horizon),
    }
    forecasts = {}
    for name, calculate in calculators.items():
        if name == "sarima" and len(values) < MIN_SARIMA_HISTORY:
            forecasts[name] = None
            continue
        try:
            forecasts[name] = calculate()
        except Exception:
            _logger.exception("Comparison model failed: %s", name)
            forecasts[name] = None
    return forecasts
