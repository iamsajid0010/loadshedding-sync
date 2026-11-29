"""Action planner: turn hourly outage probabilities into run/charge windows and a fuel estimate.

Pure functions (no database), mirrored in JavaScript at frontend/src/lib/planner.js
so the GitHub-Pages demo gives identical answers. Keep the two in sync.

Fuel model (deliberately simple and stated in the UI):
  * `generator_lph` is the generator's fuel use (litres/hour) when ALL listed loads run.
  * In an hour with expected outage probability p, running loads draw
        p * generator_lph * (active_kw / total_kw)   litres on average.
  * Saving = (fuel with the naive schedule) - (fuel with the recommended schedule).
The naive schedule starts every load at the same usual start hour (default 9:00).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

EARLIEST, LATEST = 6, 22        # operating window for scheduling (hours of the day)
USUAL_START = 9                 # when people typically switch everything on
LIKELY, POSSIBLE = 0.5, 0.3     # probability levels used to describe windows


@dataclass
class Load:
    name: str
    power_kw: float
    hours: float
    kind: str = "machine"       # 'machine' or 'battery' (charging)

    def validate(self) -> "Load":
        if not (0 < self.power_kw <= 5000) or not (0 < self.hours <= 24) or self.kind not in ("machine", "battery"):
            raise ValueError("invalid_load")
        return self


def windows_from_hourly(p: list[float]) -> list[dict]:
    """Group consecutive hours into 'likely' (>=50%) and 'possible' (30-50%) outage windows.

    `p` of each window is the *average hourly probability* across its hours.
    """
    def level(x: float) -> str | None:
        return "likely" if x >= LIKELY else "possible" if x >= POSSIBLE else None

    out: list[dict] = []
    h = 0
    while h < 24:
        lv = level(p[h])
        if lv is None:
            h += 1
            continue
        e = h
        while e + 1 < 24 and level(p[e + 1]) == lv:
            e += 1
        seg = p[h:e + 1]
        out.append({"start": h, "end": e + 1, "p": round(sum(seg) / len(seg), 3),
                    "peak": round(max(seg), 3), "level": lv})
        h = e + 1
    return out


def _cost(p: list[float], start: int, hours: int) -> float:
    return sum(p[start:start + hours])


def quiet_windows(p: list[float], length: int = 2, k: int = 2) -> list[dict]:
    """Lowest-risk non-overlapping `length`-hour windows inside the operating day."""
    starts = sorted(range(EARLIEST, LATEST - length + 1), key=lambda s: (_cost(p, s, length), s))
    chosen: list[int] = []
    for s in starts:
        if all(abs(s - c) >= length for c in chosen):
            chosen.append(s)
        if len(chosen) == k:
            break
    return [{"start": s, "end": s + length, "p": round(_cost(p, s, length) / length, 3)} for s in sorted(chosen)]


def _litres(p: list[float], schedule: list[tuple[int, int, float]], total_kw: float, lph: float) -> tuple[float, float]:
    """Expected litres and expected generator-hours for a schedule of (start, hours, kw)."""
    litres = gen_hours = 0.0
    for hour in range(24):
        active = sum(kw for s, h, kw in schedule if s <= hour < s + h)
        if active > 0:
            litres += p[hour] * lph * (active / total_kw)
            gen_hours += p[hour]
    return litres, gen_hours


def plan(p: list[float], loads: list[Load], generator_lph: float = 0.0, fuel_price: float = 0.0) -> dict:
    """Recommend a start hour for each load and estimate the generator fuel saved."""
    if len(p) != 24:
        raise ValueError("need 24 hourly probabilities")
    loads = [l.validate() for l in loads]
    total_kw = sum(l.power_kw for l in loads) or 1.0
    likely = [w for w in windows_from_hourly(p) if w["level"] == "likely"]
    deadline = likely[0]["start"] if likely else None   # charge batteries before the first likely outage

    recs: list[dict] = []
    planned_sched: list[tuple[int, int, float]] = []
    naive_sched: list[tuple[int, int, float]] = []
    for load in sorted(loads, key=lambda l: (-l.power_kw * l.hours, l.name)):
        h = max(1, math.ceil(load.hours))
        starts = list(range(EARLIEST, max(EARLIEST, LATEST - h) + 1))
        before = None
        if load.kind == "battery" and deadline is not None and deadline - EARLIEST >= h:
            starts = list(range(EARLIEST, deadline - h + 1))
            before = deadline
        best = min(starts, key=lambda s: (_cost(p, s, h), s))
        naive = max(EARLIEST, min(USUAL_START, 24 - h))
        planned_sched.append((best, h, load.power_kw))
        naive_sched.append((naive, h, load.power_kw))
        recs.append({
            "name": load.name, "kind": load.kind, "power_kw": load.power_kw, "hours": h,
            "start": best, "end": best + h, "avg_p": round(_cost(p, best, h) / h, 3),
            "naive_start": naive, "naive_avg_p": round(_cost(p, naive, h) / h, 3),
            "before": before,
        })

    n_l, n_g = _litres(p, naive_sched, total_kw, generator_lph) if loads else (0.0, 0.0)
    p_l, p_g = _litres(p, planned_sched, total_kw, generator_lph) if loads else (0.0, 0.0)
    saved = max(0.0, n_l - p_l)
    machines = [r for r in recs if r["kind"] == "machine"]
    main = machines[0] if machines else None  # heaviest machine = the headline run window
    batteries = [r for r in recs if r["kind"] == "battery"]
    return {
        "recommendations": recs,
        "run_window": {"start": main["start"], "end": main["end"]} if main else None,
        "charge_before": (batteries[0]["before"] if batteries and batteries[0]["before"] is not None else deadline)
        if batteries else None,
        "risk_windows": likely,
        "quiet_windows": quiet_windows(p),
        "fuel": {
            "generator_lph": generator_lph, "fuel_price": fuel_price,
            "naive_litres": round(n_l, 2), "planned_litres": round(p_l, 2),
            "litres_saved": round(saved, 2), "taka_saved": round(saved * fuel_price, 0),
            "generator_hours_naive": round(n_g, 2), "generator_hours_planned": round(p_g, 2),
        },
    }
