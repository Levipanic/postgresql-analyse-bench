from dataclasses import dataclass
from datetime import datetime
from statistics import median

from pg_load_forecast.forecasting.events import MINUTE, episodes


@dataclass
class Warning:
    issued: datetime
    expected: datetime
    start: datetime
    end: datetime


def deduplicate(warnings):
    active = []
    for warning in sorted(warnings, key=lambda item: (item.issued, item.expected)):
        overlapping = [item for item in active if item.start < warning.end and warning.start < item.end]
        if overlapping:
            first = min(overlapping, key=lambda item: (item.issued, item.expected))
            warning = Warning(
                first.issued, first.expected,
                min(warning.start, *(item.start for item in overlapping)),
                max(warning.end, *(item.end for item in overlapping)),
            )
            active = [item for item in active if item not in overlapping]
        active.append(warning)
    return sorted(active, key=lambda item: (item.issued, item.expected))


def score_alerts(warnings, actual, tolerance_minutes):
    rows = []
    unmatched = set(actual)
    leads = []
    for warning in deduplicate(warnings):
        candidates = [
            event for event in unmatched
            if warning.issued < event.start
            and abs(event.start - warning.expected) <= tolerance_minutes * MINUTE
        ]
        event = min(candidates, key=lambda event: (abs(event.start - warning.expected), event.start), default=None)
        lead = None
        if event is not None:
            unmatched.remove(event)
            lead = (event.start - warning.issued).total_seconds() / 60
            leads.append(lead)
        rows.append({
            "outcome": "matched" if event is not None else "false_warning",
            "issued_at": warning.issued, "predicted_start": warning.expected,
            "predicted_end": warning.end, "actual_start": event.start if event is not None else None,
            "lead_minutes": lead,
        })
    emitted = len(rows)
    for event in sorted(unmatched, key=lambda event: event.start):
        rows.append({
            "outcome": "missed", "issued_at": None, "predicted_start": None,
            "predicted_end": None, "actual_start": event.start, "lead_minutes": None,
        })
    hits = len(leads)
    return {
        "warnings": emitted, "events": len(actual), "true_positive": hits,
        "false_warnings": emitted - hits, "missed": len(unmatched),
        "precision": hits / emitted if emitted else None,
        "recall": hits / len(actual) if actual else None,
        "median_lead_minutes": median(leads) if leads else None,
    }, rows


def comparable_alerts(curves, observations, horizon, threshold, minimum, merge, tolerance):
    """Evaluate events only where every model issued a forecast and there is a valid fact."""
    observations_covered = {}
    by_model = {name: [] for name in curves[0].predictions} if curves else {}
    for curve in curves:
        if any(values is None for values in curve.predictions.values()):
            continue
        targets = [curve.origin + index * MINUTE for index in range(1, horizon + 1)]
        complete = {}
        for target in targets:
            observed = observations.get(target)
            minute_start = target - MINUTE
            if observed is not None and minute_start >= curve.issued and observed.actual is not None:
                complete[target] = minute_start
                observations_covered[minute_start] = observed.actual
        for model, queue in by_model.items():
            samples = [
                (complete[target], prediction)
                for target, prediction in zip(targets, curve.predictions[model][:horizon])
                if target in complete
            ]
            for event in episodes(samples, threshold, minimum, merge):
                queue.append(Warning(curve.issued, event.start, event.start, event.end))

    actual = episodes(sorted(observations_covered.items()), threshold, minimum, merge)
    results = {}
    for model, warnings in by_model.items():
        scores, events = score_alerts(warnings, actual, tolerance)
        results[model] = dict(scores, observed_minutes=len(observations_covered)), events
    return results
