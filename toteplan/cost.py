"""Money and 'what if' on top of the formulas in planner.py."""
from __future__ import annotations

import math

import numpy as np

from .common import load_param_table
from .planner import evaluate


def bisect(f, lo: float, hi: float, steps: int = 60) -> float | None:
    """x with f(x) = 0 for a monotone f on [lo, hi]; None if there is no sign change."""
    a, b = f(lo), f(hi)
    if a * b > 0:
        return None
    for _ in range(steps):
        mid = (lo + hi) / 2
        if f(mid) * a > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def gap(x: dict, years: float) -> float:
    """Saving over ``years`` minus the investment: positive means paid back in time."""
    r = evaluate(x)
    return r["saving"] * years - r["invest"]


def needed_value(x: dict, key: str, lo: float, hi: float, years: float) -> float | None:
    """Value of one input at which the investment is paid back in exactly ``years`` (others unchanged)."""
    return bisect(lambda v: gap({**x, key: v}, years), lo, hi)


def compare(key: str, base: dict, low: dict, high: dict) -> dict:
    """What the life-long costs do when ``key`` goes from its low to its high value (inputs of the three cases)."""
    a, b = evaluate(low), evaluate(high)
    extra = lambda r: r["robot_total"] - r["manual_total"]  # noqa: E731
    return {"key": key, "low": low[key], "high": high[key], "robots": [a["robots"], b["robots"]], "payback": [a["payback"], b["payback"]],
            "extra_cost": [extra(a), extra(b)], "width": abs(extra(a) - extra(b)), "base_extra_cost": extra(evaluate(base))}


def swing(x: dict, ranges: dict[str, tuple[float, float]]) -> list[dict]:
    """Move one input at a time from its low to its high value."""
    return sorted((compare(k, x, {**x, k: lo}, {**x, k: hi}) for k, (lo, hi) in ranges.items()), key=lambda r: -r["width"])


def free_ranges(skip=()) -> dict[str, tuple[float, float]]:
    """Every parameter whose range is wider than a point."""
    return {k: (v["low"], v["high"]) for k, v in load_param_table().items() if v["low"] < v["high"] and k not in skip}


def draw_many(x: dict, ranges: dict[str, tuple[float, float]], n: int, seed: int, integers=(), even: bool = False) -> dict:
    """All inputs at once, each from a triangle (low, base, high), or with ``even`` anywhere in its range with the same
    chance. How often would buying be worth it?"""
    rng = np.random.default_rng(seed)
    pay, robots = [], []
    for _ in range(n):
        y = dict(x)
        for k, (lo, hi) in ranges.items():
            v = rng.uniform(lo, hi) if even else rng.triangular(lo, x[k], hi)
            y[k] = int(round(v)) if k in integers else v
        r = evaluate(y)
        pay.append(r["payback"])
        robots.append(r["robots"])
    pay = np.array(pay)
    return {"draws": n, "within_5_years": float((pay <= 5).mean()), "within_life": float((pay <= x["life"]).mean()),
            "never": float(np.isinf(pay).mean()), "median_payback": float(np.median(pay)) if not math.isinf(np.median(pay)) else None,
            "robots_p5": float(np.percentile(robots, 5)), "robots_p95": float(np.percentile(robots, 95))}
