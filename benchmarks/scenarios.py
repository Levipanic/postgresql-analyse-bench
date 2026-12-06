from dataclasses import dataclass
from math import ceil


@dataclass(frozen=True)
class Phase:
    duration_seconds: int
    rate_tps: int
    script: str
    event: str


def phases(scenario, duration, phase_seconds, low, high, spike_phase=None):
    count = ceil(duration / phase_seconds)
    pulse = count * 3 // 4 if spike_phase is None else spike_phase
    if scenario == "S4" and not 0 < pulse < count - 1:
        raise ValueError("S4 needs a surge phase with at least one phase before and after it")

    for index in range(count):
        seconds = min(phase_seconds, duration - index * phase_seconds)
        if scenario == "S1":
            peak = index % 4 >= 2
            yield Phase(seconds, high if peak else low, "activity.sql", "peak" if peak else "baseline")
        elif scenario == "S2":
            rate = round(low + (high - low) * index / max(count - 1, 1))
            yield Phase(seconds, rate, "activity.sql", "ramp")
        elif scenario == "S3":
            reading = index % 4 >= 2
            yield Phase(seconds, high, "read.sql" if reading else "activity.sql", "read" if reading else "update")
        elif scenario == "S4":
            yield Phase(seconds, high if index == pulse else low, "activity.sql", "surge" if index == pulse else "baseline")
        else:
            raise ValueError(f"unsupported scenario: {scenario}")
