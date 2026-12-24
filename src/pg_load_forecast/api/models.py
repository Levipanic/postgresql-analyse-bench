from datetime import datetime
from enum import IntEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Horizon(IntEnum):
    FIFTEEN = 15
    THIRTY = 30


ForecastState = Literal["ready", "warming_up", "stale", "unavailable"]
Quality = Literal["ok", "partial", "missing", "reset"]


class Error(BaseModel):
    code: str
    message: str


class Health(BaseModel):
    status: Literal["ok"]


class SourceState(BaseModel):
    name: Literal["pg_stat_database", "pg_stat_statements", "pg_stat_bgwriter"]
    state: Literal["ready", "unavailable", "unknown"]
    last_success_at: datetime | None
    error_code: str | None


class Status(BaseModel):
    checked_at: datetime
    storage_state: Literal["ready", "unavailable"]
    last_successful_snapshot_at: datetime | None
    forecast_state: ForecastState
    sources: list[SourceState]


class MetricPoint(BaseModel):
    minute_end: datetime
    tps: float | None
    blocks_read: float | None
    temp_bytes: float | None
    statement_avg_ms: float | None
    coverage_seconds: float
    quality: Quality
    suspect: bool


class ClusterPoint(BaseModel):
    minute_end: datetime
    buffers_clean: float | None
    maxwritten_clean: float | None
    buffers_alloc: float | None
    coverage_seconds: float
    quality: Quality


class History(BaseModel):
    database_points: list[MetricPoint]
    cluster_points: list[ClusterPoint]


class ForecastMeta(BaseModel):
    run_id: UUID
    origin_at: datetime
    issued_at: datetime
    model: str
    model_version_id: str
    steps: int
    threshold_tps: float


class ForecastPoint(BaseModel):
    step_minutes: int
    target_at: datetime
    predicted_tps: float
    actual_tps: float | None


class Alert(BaseModel):
    threshold_tps: float
    first_crossing_at: datetime
    peak_at: datetime
    peak_tps: float


class ForecastView(BaseModel):
    run: ForecastMeta
    horizon_minutes: Horizon
    points: list[ForecastPoint]
    alert: Alert | None


class QuietWindow(BaseModel):
    start_at: datetime
    end_at: datetime
    duration_minutes: int
    mean_predicted_tps: float


class LatestForecast(BaseModel):
    state: ForecastState
    forecast: ForecastView | None
    quiet_window: QuietWindow | None


class Archive(BaseModel):
    runs: list[ForecastMeta]


class ComparisonObservation(BaseModel):
    minute_end: datetime
    tps: float


class Comparison(BaseModel):
    calculated_at: datetime
    origin_at: datetime
    season_minutes: int
    history: list[ComparisonObservation]
    targets: list[datetime]
    forecasts: dict[Literal["naive", "seasonal_naive", "arima", "sarima", "prophet"], list[float] | None]


class QueryEntry(BaseModel):
    query_id: str
    user_id: str
    toplevel: bool
    calls: float
    total_exec_ms: float
    mean_exec_ms: float | None


class TopQueries(BaseModel):
    queries: list[QueryEntry]
