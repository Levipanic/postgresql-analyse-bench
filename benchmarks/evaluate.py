"""Replay stored PostgreSQL observations in timestamp order and score forecasts."""

import argparse
import csv
import json
import os
import platform
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from math import isfinite, sqrt
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from pg_load_forecast.forecasting.events import MINUTE
from pg_load_forecast.forecasting.methods import apply_arima, apply_prophet, baseline, fit_arima, fit_prophet

from .alert_scores import comparable_alerts


MODELS = ("naive", "seasonal_naive", "arima", "prophet")


@dataclass(frozen=True)
class Observation:
    end: datetime
    ready: datetime
    actual: float | None
    usable: bool
    datid: str


@dataclass(frozen=True)
class Replay:
    origin: datetime
    issued: datetime
    predictions: dict
    failures: dict


def load_observations(path):
    with path.open(encoding="utf-8", newline="") as entries:
        rows = {}
        for row in csv.DictReader(entries):
            end = datetime.fromisoformat(row["minute_end"]).astimezone(UTC)
            ready = datetime.fromisoformat(row["ready_at"]).astimezone(UTC)
            quality = row["quality"]
            actual = float(row["tps"]) if row["tps"] and quality in ("ok", "suspect") else None
            if end in rows or ready < end or (actual is not None and not isfinite(actual)):
                raise ValueError("invalid observation timestamps or TPS")
            rows[end] = Observation(end, ready, actual, quality == "ok" and actual is not None, row["datid"])
    return rows


def compatible_window(observations, origin, issued, limit):
    newest = observations[origin]
    window = []
    for index in range(limit):
        sample = observations.get(origin - index * MINUTE)
        if sample is None or not sample.usable or sample.datid != newest.datid or sample.ready > issued:
            break
        window.append(sample)
    return window[::-1]


def training_segment(observations, boundary):
    current, best = [], []
    for item in sorted(observations.values(), key=lambda row: row.end):
        if item.end > boundary:
            break
        if not item.usable or item.ready > boundary:
            current = []
            continue
        if current and (current[-1].end + MINUTE != item.end or current[-1].datid != item.datid):
            current = []
        current.append(item)
        if len(current) >= len(best):
            best = current[:]
    return best


def fit_models(history, period, scenario):
    values = [row.actual for row in history]
    for name in MODELS:
        if name in ("naive", "seasonal_naive"):
            yield name, None, 0.0
            continue
        started = perf_counter()
        model = fit_arima(values) if name == "arima" else fit_prophet(
            [(row.end, row.actual) for row in history], seasonal_minutes=period if scenario == "S1" else None,
        )
        yield name, model, perf_counter() - started


def forecast(model, values, steps, period, origin, parameters):
    if model == "naive":
        return baseline(values, steps)
    if model == "seasonal_naive":
        return baseline(values, steps, period)
    if model == "arima":
        return apply_arima(values, steps, parameters)
    return apply_prophet(parameters, origin, steps)


def replay(observations, first, last, horizons, period, minimum, models, inference):
    for i in range(int((last - first) / MINUTE)):
        origin = first + i * MINUTE
        sample = observations.get(origin)
        issued = sample.ready if sample else origin
        history = compatible_window(observations, origin, issued, max(period, minimum)) if sample else []
        values = [row.actual for row in history]
        steps = min(horizons[-1], int((last - origin) / MINUTE))
        if steps < horizons[0]:
            break
        predictions, failures = {}, {}
        for name in MODELS:
            required = {"naive": 1, "seasonal_naive": period, "arima": minimum, "prophet": 1}[name]
            if len(values) < required:
                predictions[name], failures[name] = None, "insufficient_history"
                continue
            started = perf_counter()
            try:
                result = forecast(name, values, steps, period, origin, models[name])
                if len(result) != steps or not all(isfinite(value) and value >= 0 for value in result):
                    raise ValueError("invalid forecast shape")
                predictions[name] = result
            except (ArithmeticError, ValueError, RuntimeError) as error:
                predictions[name], failures[name] = None, f"forecast_error:{type(error).__name__}"
            inference[name].append(perf_counter() - started)
        yield Replay(origin, issued, predictions, failures)


def accuracy(curves, observations, split, horizon, end):
    errors = {name: [] for name in MODELS}
    available = dict.fromkeys(MODELS, 0)
    expected, actual_count = 0, 0
    predictions = []
    candidates = []
    for curve in curves:
        stop = curve.origin + horizon * MINUTE
        if stop > end:
            continue
        candidates.append(curve)
        expected += 1
        value = observations.get(stop)
        actual = value.actual if value else None
        if actual is not None:
            actual_count += 1
        timely = stop > curve.issued
        common = actual is not None and timely and all(points is not None for points in curve.predictions.values())
        for name, points in curve.predictions.items():
            estimate = None if points is None else points[horizon - 1]
            if estimate is not None and actual is not None and timely:
                available[name] += 1
                if common:
                    errors[name].append(abs(estimate - actual))
            predictions.append({
                "split": split, "model": name, "horizon_minutes": horizon, "origin_at": curve.origin,
                "issued_at": curve.issued if estimate is not None else None,
                "issued_at_kind": "replayed_from_ready_at" if estimate is not None else None, "target_at": stop,
                "predicted_tps": estimate, "actual_tps": actual, "common_pair": common,
                "reason": curve.failures.get(name) or (
                    "issued_after_target" if not timely else "actual_unavailable" if actual is None else None
                ),
            })
    metrics = []
    for name, absolute in errors.items():
        metrics.append({
            "split": split, "model": name, "horizon_minutes": horizon,
            "expected_pairs": expected, "valid_actuals": actual_count, "available_pairs": available[name],
            "coverage": available[name] / actual_count if actual_count else None,
            "common_pairs": len(absolute), "mae_tps": mean(absolute) if absolute else None,
            "rmse_tps": sqrt(mean(error ** 2 for error in absolute)) if absolute else None,
        })
    return metrics, predictions, candidates


def write_csv(path, rows, columns=()):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else columns)
        writer.writeheader()
        writer.writerows(rows)


def plot(directory, curves, observations, threshold, run_id):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    available = [curve for curve in curves if all(value is not None for value in curve.predictions.values())]
    if not available:
        return
    curve = available[len(available) // 2]
    steps = len(curve.predictions["naive"])
    times = [curve.origin + index * MINUTE for index in range(1, steps + 1)]
    actual = [observations[time].actual if time in observations else None for time in times]
    fig, axis = plt.subplots(figsize=(10, 4))
    axis.plot(times, actual, color="black", linewidth=2, label="Факт")
    for name, values in curve.predictions.items():
        axis.plot(times, values, label=name)
    axis.axhline(threshold, linestyle=":", label="Порог")
    axis.set(xlabel="Конец минуты, UTC", ylabel="Транзакций/с",
             title=f"{run_id} · выпуск {curve.issued:%Y-%m-%d %H:%M:%S} UTC")
    axis.legend()
    fig.autofmt_xdate()
    fig.savefig(directory / "forecast.png", bbox_inches="tight")
    plt.close(fig)


def main():
    import resource

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--train-minutes", type=int, default=60)
    parser.add_argument("--validation-minutes", type=int, default=60)
    parser.add_argument("--period", type=int, default=20)
    parser.add_argument("--min-history", type=int, default=15)
    parser.add_argument("--horizons", type=int, nargs="+", default=[15, 30, 60, 120, 180])
    parser.add_argument("--min-exceedance", type=int, default=2)
    parser.add_argument("--merge-gap", type=int, default=1)
    parser.add_argument("--tolerance", type=int, default=5)
    parser.add_argument("--allow-incomplete", action="store_true", help="allow an explicitly partial export for a smoke check")
    args = parser.parse_args()
    args.horizons = sorted(set(args.horizons))
    if not (
        1 <= args.horizons[0] <= args.horizons[-1] <= 180 and 1 <= args.min_history <= args.train_minutes
        and 2 <= args.period <= args.train_minutes and args.validation_minutes > args.horizons[0]
        and args.min_exceedance >= 1 and args.merge_gap >= 0 and args.tolerance >= 0
    ):
        parser.error("invalid split, season length, history window or alert rules")
    manifest = json.loads((args.run / "manifest.json").read_text(encoding="utf-8"))
    if manifest["state"] != "complete" and not args.allow_incomplete:
        parser.error("the source run is not complete")
    observations = load_observations(args.run / "metric_minutes.csv")
    if manifest.get("started_at"):
        workload_start = datetime.fromisoformat(manifest["started_at"]).astimezone(UTC)
        observations = {end: row for end, row in observations.items() if end - MINUTE >= workload_start}
    if not observations:
        parser.error("the run contains no closed minutes")
    start, end = min(observations), max(observations)
    train_end = start + (args.train_minutes - 1) * MINUTE
    validation_end = train_end + args.validation_minutes * MINUTE
    if end - validation_end < args.horizons[0] * MINUTE:
        parser.error("not enough observed minutes for the smallest test horizon")

    training = training_segment(observations, train_end)
    if len(training) < max(6, args.period, args.min_history):
        parser.error("insufficient consecutive observations before the training boundary")
    ordered_training = sorted(row.actual for row in training)
    threshold = ordered_training[int(0.75 * (len(ordered_training) - 1))]
    scenario = manifest["parameters"]["scenario"]
    models, resources = {}, {}
    for name, model, elapsed in fit_models(training, args.period, scenario):
        models[name] = model
        resources[name] = {"model": name, "fit_seconds": elapsed, "worker_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

    directory = args.output or args.run / "evaluation"
    directory.mkdir(parents=True)
    inference = {name: [] for name in MODELS}
    all_metrics, all_predictions, alert_metrics, alert_events = [], [], [], []
    for split, begin, finish in (("validation", train_end, validation_end), ("test", validation_end, end)):
        curves = list(replay(observations, begin, finish, args.horizons, args.period, args.min_history, models, inference))
        for horizon in args.horizons:
            metrics, predictions, candidates = accuracy(curves, observations, split, horizon, finish)
            all_metrics.extend(metrics)
            all_predictions.extend(predictions)
            if split != "test":
                continue
            alerts = comparable_alerts(
                candidates, observations, horizon, threshold, args.min_exceedance, args.merge_gap, args.tolerance,
            )
            for name in MODELS:
                scores, events = alerts.get(name, ({
                    "warnings": 0, "events": 0, "true_positive": 0, "false_warnings": 0,
                    "missed": 0, "precision": None, "recall": None,
                    "median_lead_minutes": None, "observed_minutes": 0,
                }, []))
                meta = {"model": name, "horizon_minutes": horizon}
                alert_metrics.append(meta | scores)
                alert_events.extend(meta | event for event in events)
        if split == "test":
            plot(directory, curves, observations, threshold, manifest["run_id"])

    preferred = {
        name: [row["mae_tps"] for row in all_metrics if row["model"] == name
               and row["split"] == "validation" and row["horizon_minutes"] <= 30 and row["mae_tps"] is not None]
        for name in MODELS if name != "prophet" and (name != "arima" or models["arima"]["converged"])
    }
    winner = min((name for name in preferred if preferred[name]), key=lambda name: mean(preferred[name]), default=None)
    evaluation = {
        "run_id": manifest["run_id"], "source_run_state": manifest["state"], "scenario": scenario,
        "evaluated_at": datetime.now(UTC).isoformat(), "source_revision": manifest["revision"],
        "evaluation_revision": os.environ.get("EVALUATION_REVISION")
        or subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "evaluation_dirty": os.environ.get("EVALUATION_DIRTY"),
        "training_boundary": train_end.isoformat(), "trained_through": training[-1].end.isoformat(),
        "training_minutes": len(training), "validation_boundary": validation_end.isoformat(), "test_end": end.isoformat(),
        "python": platform.python_version(), "libraries": {name: version(name) for name in ("statsmodels", "prophet", "pandas")},
        "horizons": args.horizons, "period": args.period, "arima": models["arima"],
        "alert_rules": {"threshold_tps": threshold, "min_exceedance": args.min_exceedance,
                        "merge_gap": args.merge_gap, "tolerance": args.tolerance},
        "preferred_supported_model_on_validation": winner,
        "product_selection_mae_tps": {name: mean(values) if values else None for name, values in preferred.items()},
        "test_horizons_with_no_common_pairs": [
            row["horizon_minutes"] for row in all_metrics
            if row["split"] == "test" and row["model"] == "naive" and row["common_pairs"] == 0
        ],
    }
    (directory / "evaluation.json").write_text(json.dumps(evaluation, indent=2) + "\n", encoding="utf-8")
    provenance = {"run_id": manifest["run_id"], "scenario": scenario}
    write_csv(directory / "forecast_metrics.csv", [provenance | row for row in all_metrics])
    write_csv(directory / "predictions.csv", [provenance | row for row in all_predictions])
    write_csv(directory / "alert_metrics.csv", [provenance | row for row in alert_metrics])
    write_csv(directory / "alert_events.csv", [provenance | row for row in alert_events], (
        "run_id", "scenario", "model", "horizon_minutes", "outcome", "issued_at", "predicted_start", "predicted_end",
        "actual_start", "lead_minutes",
    ))
    write_csv(directory / "resources.csv", [
        provenance | resources[name] | {
            "inference_calls": len(inference[name]),
            "median_external_inference_ms": 1000 * median(inference[name]) if inference[name] else None,
        }
        for name in MODELS
    ])
    print(directory)


if __name__ == "__main__":
    main()
