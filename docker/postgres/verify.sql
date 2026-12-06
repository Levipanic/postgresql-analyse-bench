SELECT version();
SELECT extname, extversion
FROM pg_extension
WHERE extname IN ('pg_stat_statements', 'plpython3u')
ORDER BY extname;

BEGIN;
CREATE FUNCTION pg_temp.lab_forecast() RETURNS jsonb
LANGUAGE plpython3u AS $$
import json
import math
import sys

import numpy
import pandas
import scipy
import statsmodels
from statsmodels.tsa.statespace.sarimax import SARIMAX

history = [10.0, 12.0, 11.0, 13.0, 12.0]
naive = [history[-1]] * 3
fitted_state = SARIMAX(history, order=(1, 0, 0), trend="n").filter([0.9, 1.0])
forecast = fitted_state.forecast(3).tolist()
if len(forecast) != 3 or not all(math.isfinite(point) and point >= 0 for point in forecast):
    plpy.error("invalid smoke forecast")
return json.dumps({
    "python": sys.version.split()[0],
    "numpy": numpy.__version__,
    "pandas": pandas.__version__,
    "scipy": scipy.__version__,
    "statsmodels": statsmodels.__version__,
    "naive": naive,
    "arima": forecast,
})
$$;
SELECT pg_temp.lab_forecast();
ROLLBACK;
