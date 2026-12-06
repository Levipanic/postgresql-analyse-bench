from datetime import timedelta
from math import isfinite


def valid_tps(values):
    values = [float(value) for value in values]
    if not all(isfinite(value) for value in values):
        raise ValueError("non-finite forecast")
    return [max(0.0, value) for value in values]


def baseline(history, steps, period=1):
    if period < 1 or len(history) < period:
        raise ValueError("insufficient history for the baseline period")
    cycle = history[-period:]
    return [cycle[index % period] for index in range(steps)]


def arima_model(values, order, seasonal_order):
    from statsmodels.tsa.statespace.sarimax import SARIMAX

    return SARIMAX(values, order=order, seasonal_order=seasonal_order, trend="c")


def fit_arima(values, order=(1, 0, 0), seasonal_order=(0, 0, 0, 0)):
    result = arima_model(values, order, seasonal_order).fit(disp=False)
    params = [float(value) for value in result.params]
    if not all(isfinite(value) for value in params):
        raise ValueError("non-finite fitted parameters")
    return {
        "order": list(order), "seasonal_order": list(seasonal_order), "params": params,
        "converged": bool(result.mle_retvals["converged"]),
    }


def apply_arima(values, steps, parameters):
    model = arima_model(values, tuple(parameters["order"]), tuple(parameters["seasonal_order"]))
    fitted = model.filter(parameters["params"])
    return valid_tps(fitted.forecast(steps))


def fit_prophet(observations, seasonal_minutes=None):
    import pandas as pd
    from prophet import Prophet

    series = pd.DataFrame(observations, columns=["ds", "y"])
    series["ds"] = pd.to_datetime(series["ds"], utc=True).dt.tz_convert(None)
    model = Prophet(
        daily_seasonality=False, weekly_seasonality=False, yearly_seasonality=False,
        uncertainty_samples=0,
    )
    if seasonal_minutes and len(series) >= 3 * seasonal_minutes:
        model.add_seasonality("observed_cycle", period=seasonal_minutes / 1440, fourier_order=3)
    return model.fit(series)


def apply_prophet(model, origin, steps):
    import pandas as pd

    dates = [origin + timedelta(minutes=index) for index in range(1, steps + 1)]
    future = pd.DataFrame({"ds": pd.to_datetime(dates, utc=True).tz_convert(None)})
    return valid_tps(model.predict(future)["yhat"])
