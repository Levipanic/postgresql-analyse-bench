import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime

from ..forecasting import comparison
from ..forecasting.events import future_samples, make_alert, quiet_window
from . import models, storage


app = FastAPI(title="PostgreSQL load forecast API", version="0.1.0")
web = Path(__file__).resolve().parents[1] / "web"
app.mount("/assets", StaticFiles(directory=web), name="assets")
_cache_lock = Lock()
_last_state = None
_had_run = False
_logger = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status = status
        self.code = code
        self.message = message


@app.exception_handler(ApiError)
async def api_error(_request: Request, error: ApiError):
    return JSONResponse(status_code=error.status, content={"code": error.code, "message": error.message})


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, _error: RequestValidationError):
    return JSONResponse(status_code=422, content={"code": "invalid_input", "message": "Некорректные параметры запроса."})


@app.exception_handler(psycopg.Error)
async def storage_error(_request: Request, _error: psycopg.Error):
    return JSONResponse(status_code=503, content={"code": "storage_unavailable", "message": "Хранилище временно недоступно."})


def time_range(start, end):
    if not timedelta(0) < end - start <= timedelta(days=7):
        raise ApiError(422, "invalid_range", "Укажите положительный интервал не длиннее семи суток.")
    return start.astimezone(UTC), end.astimezone(UTC)


Start = Annotated[AwareDatetime, Query(alias="from")]
End = Annotated[AwareDatetime, Query(alias="to")]
Horizon = Annotated[models.Horizon, Query()]
READ_ERRORS = {422: {"model": models.Error}, 503: {"model": models.Error}}


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(web / "index.html")


@app.get("/healthz", operation_id="health", response_model=models.Health)
def health():
    return {"status": "ok"}


@app.get("/api/v1/status", operation_id="getStatus", response_model=models.Status)
def status():
    global _last_state, _had_run
    now = datetime.now(UTC)
    try:
        with storage.reading() as conn:
            state = storage.source_state(conn)
            run = storage.latest(conn)
        with _cache_lock:
            if _last_state is None or (state and state["last_attempt_at"] > _last_state["last_attempt_at"]):
                _last_state = state
            _had_run = run is not None
        available = True
        forecast_state = storage.forecast_state(state, run, now)
    except psycopg.Error:
        with _cache_lock:
            state = _last_state
            forecast_state = "stale" if _had_run else "unavailable"
        available = False
    return {
        "checked_at": now,
        "storage_state": "ready" if available else "unavailable",
        "last_successful_snapshot_at": state["last_success_at"] if state else None,
        "forecast_state": forecast_state,
        "sources": storage.source_details(state, now, available),
    }


@app.get("/api/v1/metrics/history", operation_id="listMetrics", response_model=models.History, responses=READ_ERRORS)
def history(start: Start, end: End):
    start, end = time_range(start, end)
    with storage.reading() as conn:
        return storage.history(conn, start, end)


@app.get("/api/v1/forecast/latest", operation_id="getLatestForecast", response_model=models.LatestForecast, responses=READ_ERRORS)
def latest(horizon_minutes: Horizon = 30, task_duration_minutes: Annotated[int, Query(ge=1, le=30)] = 5):
    if task_duration_minutes > horizon_minutes:
        raise ApiError(422, "invalid_input", "Длительность задачи больше горизонта прогноза.")
    with storage.reading() as conn:
        state = storage.source_state(conn)
        run = storage.latest(conn)
        points = storage.points(conn, run, horizon_minutes) if run is not None else []
    now = datetime.now(UTC)
    freshness = storage.forecast_state(state, run, now)
    if run is None:
        return {"state": freshness, "forecast": None, "quiet_window": None}
    eligible = future_samples(points, now)
    window = quiet_window(eligible, run["threshold_tps"], task_duration_minutes) if freshness == "ready" else None
    return {
        "state": freshness, "forecast": forecast_view(run, horizon_minutes, points, eligible),
        "quiet_window": window,
    }


def forecast_view(run, horizon, points, eligible):
    alert = make_alert(eligible, run["threshold_tps"], run["min_exceedance_minutes"], run["merge_gap_minutes"])
    return {"run": run, "horizon_minutes": horizon, "points": points, "alert": alert}


@app.post(
    "/api/v1/forecast/compare", operation_id="compareForecasts", response_model=models.Comparison,
    responses={409: {"model": models.Error}, 503: {"model": models.Error}},
)
def compare_forecasts(steps: Annotated[int, Query(ge=15, le=30)] = 15):
    with storage.reading() as conn:
        history = storage.comparison_history(conn, comparison.MAX_HISTORY)
    if not history or datetime.now(UTC) - history[-1]["minute_end"] > timedelta(minutes=3):
        raise ApiError(409, "no_recent_history", "Нет свежих измерений TPS. Проверьте, запущен ли сборщик.")
    if len(history) < comparison.MIN_HISTORY:
        raise ApiError(409, "insufficient_history",
                       f"Нужно {comparison.MIN_HISTORY} минут подряд; сейчас доступно {len(history)}. Попробуйте чуть позже.")
    try:
        forecasts = comparison.compare(history, steps)
    except (ArithmeticError, ValueError, RuntimeError):
        _logger.exception("Model comparison failed")
        raise ApiError(503, "comparison_failed", "Не удалось рассчитать модели по текущим данным.") from None
    origin = history[-1]["minute_end"]
    return {
        "calculated_at": datetime.now(UTC), "origin_at": origin, "season_minutes": comparison.SEASON,
        "history": history, "forecasts": forecasts,
        "targets": [origin + step * comparison.MINUTE for step in range(1, steps + 1)],
    }


@app.get("/api/v1/forecasts", operation_id="listForecastRuns", response_model=models.Archive, responses=READ_ERRORS)
def list_forecasts(before: AwareDatetime | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    with storage.reading() as conn:
        return {"runs": storage.archive(conn, before, limit)}


@app.get(
    "/api/v1/forecasts/{run_id}", operation_id="getForecastRun",
    response_model=models.ForecastView, responses={**READ_ERRORS, 404: {"model": models.Error}},
)
def archived(run_id: UUID, horizon_minutes: Horizon = 30):
    with storage.reading() as conn:
        run = storage.archived(conn, run_id)
        if run is None:
            raise ApiError(404, "not_found", "Выпуск прогноза не найден.")
        points = storage.points(conn, run, horizon_minutes)
    return forecast_view(run, horizon_minutes, points, future_samples(points, run["issued_at"]))


@app.get("/api/v1/queries/top", operation_id="listTopQueries", response_model=models.TopQueries, responses=READ_ERRORS)
def top_queries(start: Start, end: End, limit: Annotated[int, Query(ge=1, le=100)] = 10):
    start, end = time_range(start, end)
    with storage.reading() as conn:
        return {"queries": storage.top_queries(conn, start, end, limit)}
