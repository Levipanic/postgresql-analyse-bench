"""Combine benchmark evaluations and report available horizons and model comparisons."""

import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from .evaluate import write_csv


def csv_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix")
    args = parser.parse_args()
    root = Path("runs")
    outcomes = []
    combined = {"forecast_metrics": [], "alert_metrics": [], "resources": []}
    for trial in ("primary", "control"):
        for scenario in range(1, 5):
            run_id = f"{args.prefix}-{trial}-s{scenario}"
            evaluation = root / run_id / "evaluation"
            data = json.loads((evaluation / "evaluation.json").read_text(encoding="utf-8"))
            metadata = {"run_id": run_id, "trial": trial, "scenario": f"S{scenario}"}
            outcomes.append(metadata | data)
            for name, rows in combined.items():
                rows.extend(metadata | row for row in csv_rows(evaluation / f"{name}.csv"))

    destination = root / f"{args.prefix}-summary"
    destination.mkdir()
    for name, rows in combined.items():
        write_csv(destination / f"{name}.csv", rows)
    write_csv(destination / "s4_alert_metrics.csv", [row for row in combined["alert_metrics"] if row["scenario"] == "S4"])

    # Macro-average validation MAE so longer or more complete runs do not dominate the choice.
    validation = {}
    for model in ("naive", "seasonal_naive", "arima"):
        values = [run["product_selection_mae_tps"].get(model) for run in outcomes]
        if all(value is not None for value in values):
            validation[model] = mean(values)

    tests = []
    per_run = {}
    for row in combined["forecast_metrics"]:
        if row["split"] == "test":
            per_run.setdefault((row["run_id"], row["horizon_minutes"]), {})[row["model"]] = row
    for (run_id, horizon), rows in per_run.items():
        for model in ("arima", "prophet"):
            candidate = rows[model]
            if not candidate["mae_tps"]:
                continue
            mae = float(candidate["mae_tps"])
            tests.append({
                "run_id": run_id, "horizon_minutes": horizon, "model": model,
                "common_pairs": candidate["common_pairs"], "mae_tps": mae,
                "mae_minus_naive_tps": mae - float(rows["naive"]["mae_tps"]),
                "mae_minus_seasonal_naive_tps": mae - float(rows["seasonal_naive"]["mae_tps"]),
            })
    write_csv(destination / "baseline_comparison.csv", tests, (
        "run_id", "horizon_minutes", "model", "common_pairs", "mae_tps",
        "mae_minus_naive_tps", "mae_minus_seasonal_naive_tps",
    ))
    print(destination)
    missing = {
        row["run_id"]: row["test_horizons_with_no_common_pairs"]
        for row in outcomes if row["test_horizons_with_no_common_pairs"]
    }
    (destination / "summary.json").write_text(json.dumps({
        "preferred_supported_model_on_validation": min(validation, key=validation.get) if validation else None,
        "validation_mean_mae_tps_across_runs": validation,
        "missing_test_horizons": missing,
        "runs": [row["run_id"] for row in outcomes],
    }, indent=2) + "\n", encoding="utf-8")
    if missing:
        print(f"Missing common test pairs: {missing}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
