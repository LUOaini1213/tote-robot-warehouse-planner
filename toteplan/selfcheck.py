"""Is the simulation itself right? Compare it with cases that have an exact answer.

* one picker, robots made instant, Poisson arrivals: the average wait must match the M/M/1 and M/D/1 formulas;
* several people serving one queue in the manual model: the average wait must match Erlang C (M/M/c);
* on real days: every line that comes in goes out, every tote returns, robot time adds up.
"""
from __future__ import annotations

import math

import numpy as np

from . import layout as L
from . import manual, storage
from .simulate import Day


def erlang_c_wait(lam: float, mu: float, c: int) -> float:
    """Average time in queue for M/M/c."""
    a = lam / mu
    top = a**c / math.factorial(c) * c / (c - a)
    p_wait = top / (sum(a**k / math.factorial(k) for k in range(c)) + top)
    return p_wait / (c * mu - lam)


def mg1_wait(lam: float, mean: float, cv2: float) -> float:
    """Pollaczek-Khinchine: average time in queue for one server; cv2 = squared variation of service time."""
    rho = lam * mean
    return rho * mean * (1 + cv2) / (2 * (1 - rho))


def one_by_one(arrive: np.ndarray, service: np.ndarray) -> float:
    """Average wait at one server, worked out customer by customer for exactly these times (no simulation)."""
    free = total = 0.0
    for a, s in zip(arrive.tolist(), service.tolist()):
        start = max(a, free)
        total += start - a
        free = start + s
    return total / len(arrive)


def _boxes(rng, n: int, lam: float, products: int) -> dict:
    return {"t": np.cumsum(rng.exponential(1 / lam, n)).tolist(), "ptr": list(range(n + 1)),
            "sku": (np.arange(n) % products).tolist(), "qty": [1] * n, "order": np.arange(n)}


def station_wait(p: dict, rho: float, n: int, exponential: bool, seed: int = 3) -> dict:
    """The picking station of the robot model, fed by instant robots."""
    q = {**p, "v": 1e15, "acc": 1e15, "v_lift": 1e9, "t_fork": 0.0, "t_hand": 0.0, "slots": 10**9, "run_h": 1e9, "carry": 1}
    mean = q["t_tote"] + q["t_line"]
    lay = L.robot_layout(1000, 20, 1, 1, q)
    rack = storage.Rack(lay, np.zeros(lay["levels"]))
    products = min(1000, rack.n)
    rng = np.random.default_rng(seed)
    boxes = _boxes(rng, n, rho / mean, products)
    service = (lambda r, base: r.exponential(base)) if exponential else (lambda r, base: base)
    day = Day(boxes, [[s] for s in range(products)], rack, lay, 30, q, seed + 100, service=service)     # not the arrivals' seed
    day.run()
    drawn = np.random.default_rng(seed + 100).exponential(mean, n) if exponential else np.full(n, mean)
    wait = float(np.mean(np.asarray(day.finish) - np.asarray(boxes["t"])) - drawn.mean())
    exact = mg1_wait(rho / mean, mean, 1.0 if exponential else 0.0)
    return {"case": f"1 个拣货台，{'拣货时间随机' if exponential else '拣货时间固定'}，忙 {rho:.0%}", "simulated_s": wait, "formula_s": exact,
            "difference": wait / exact - 1, "one_by_one_s": one_by_one(np.asarray(boxes["t"]), drawn)}


def people_wait(p: dict, c: int, rho: float, n: int, seed: int = 4) -> dict:
    """The manual model with one box per tour, so that it becomes c servers and one queue."""
    q = {**p, "cart_boxes": 1}
    mean = 600.0
    rng = np.random.default_rng(seed)
    lam = rho * c / mean
    boxes = _boxes(rng, n, lam, 1)
    day = manual.ManualDay(boxes, (np.zeros(1, int), np.zeros(1)), {}, c, q, seed + 100, service=lambda r, b: r.exponential(mean))
    day.env.run(until=day.over)
    wait = float(np.mean(np.asarray(day.finish) - np.asarray(boxes["t"]))) - mean
    exact = erlang_c_wait(lam, 1 / mean, c)
    return {"case": f"{c} 个人排一队，忙 {rho:.0%}", "simulated_s": wait, "formula_s": exact, "difference": wait / exact - 1}


def balance(rows: list[dict]) -> dict:
    """Largest imbalance over a set of simulated days (all three should be zero)."""
    return {"days": len(rows), "lines_missing": max(abs(r["lines"] - r["lines_done"]) for r in rows),
            "robot_seconds_missing": max(r["clock_gap"] for r in rows)}
