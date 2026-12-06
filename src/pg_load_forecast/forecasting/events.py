from dataclasses import dataclass
from datetime import datetime, timedelta


MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class Episode:
    start: datetime
    end: datetime


def episodes(samples, threshold, minimum, merge_gap):
    """Return sustained above-threshold events from ordered minute starts."""
    batches = []
    known = set()
    for time, value in samples:
        if value is not None:
            known.add(time)
        if value is None or value <= threshold:
            continue
        if batches and batches[-1].end == time:
            batches[-1] = Episode(batches[-1].start, time + MINUTE)
        else:
            batches.append(Episode(time, time + MINUTE))

    merged = []
    for event in batches:
        if event.end - event.start < minimum * MINUTE:
            continue
        if merged:
            previous = merged[-1]
            gap = int((event.start - previous.end) / MINUTE)
            if 0 <= gap <= merge_gap and all(previous.end + i * MINUTE in known for i in range(gap)):
                merged[-1] = Episode(previous.start, event.end)
                continue
        merged.append(event)
    return merged


def future_samples(points, cutoff):
    return [
        (point["target_at"] - MINUTE, point["predicted_tps"])
        for point in points if point["target_at"] - MINUTE >= cutoff
    ]


def make_alert(samples, threshold, minimum, merge_gap):
    events = episodes(samples, threshold, minimum, merge_gap)
    if not events:
        return None
    peak_time, peak = max((sample for sample in samples if sample[1] is not None), key=lambda sample: sample[1])
    return {
        "threshold_tps": threshold, "first_crossing_at": events[0].start,
        "peak_at": peak_time, "peak_tps": peak,
    }


def quiet_window(samples, threshold, duration):
    eligible = []
    for index in range(len(samples) - duration + 1):
        window = samples[index:index + duration]
        start = window[0][0]
        if all(value is not None and value <= threshold and time == start + offset * MINUTE
               for offset, (time, value) in enumerate(window)):
            eligible.append((sum(value for _, value in window) / duration, start))
    if not eligible:
        return None
    mean, start = min(eligible)
    return {
        "start_at": start, "end_at": start + duration * MINUTE,
        "duration_minutes": duration, "mean_predicted_tps": mean,
    }
