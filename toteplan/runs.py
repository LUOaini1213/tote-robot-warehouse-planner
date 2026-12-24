"""Run many days: one place that puts orders, stock, building and simulation together."""
from __future__ import annotations

import numpy as np

from . import layout as L
from . import manual, storage
from .demand import CLOSE_H, OPEN_H, Work, month_starts, storage_need
from .planner import up
from .simulate import Day, boxes_of_day, refills_of_day, summarise


def positions_needed(w: Work, p: dict, stock_factor: float = 1.0) -> int:
    """Largest monthly need, divided by the highest fill we allow."""
    need = max(r["totes"] for r in storage_need(w, p["cover_days"] * stock_factor, p["units_tote"]))
    return up(need / p["fill"])


class Site:
    """Order data plus the product places of every month (cached per building)."""

    def __init__(self, w: Work, p: dict, policy: str = "popular", seed: int = 1, stock_factor: float = 1.0):
        self.w, self.p, self.policy, self.seed = w, dict(p), policy, seed
        self.p["cover_days"] = p["cover_days"] * stock_factor
        starts = month_starts(w)
        keys = list(starts)
        self.month = {m: (starts[m], starts[keys[i + 1]] if i + 1 < len(keys) else len(w.days)) for i, m in enumerate(keys)}
        self.cache: dict = {}
        self.squeezed: dict = {}                                # months in which less stock had to be kept, and how much

    def _fit(self, m: str, make):
        """Product places for month m; if the stock does not fit, keep fewer days of it."""
        p = dict(self.p)
        while True:
            try:
                return make(p)
            except storage.NoRoom:
                p["cover_days"] *= 0.95
                self.squeezed[m] = p["cover_days"]

    def busiest(self, n: int | None) -> list[int]:
        """The n busiest simulated days, in calendar order (all days if n is None)."""
        days = np.array(list(self.w.sim_days()))
        if n is None or n >= len(days):
            return days.tolist()
        lines = self.w.day_lines()[days]
        return sorted(days[np.argsort(-lines, kind="stable")[:n]].tolist())

    def _robot_places(self, lay: dict, m: str):
        key = ("robot", lay["aisles"], lay["bays"], lay["levels"], m)
        rack_key = key[:4]
        if rack_key not in self.cache:
            h = np.array(L.level_heights(lay["levels"], self.p["level_pitch"]))
            self.cache[rack_key] = storage.Rack(lay, 2 * np.abs(h - (h[0] + h[-1]) / 2) / self.p["v_lift"])
        rack = self.cache[rack_key]
        if key not in self.cache:
            a, b = self.month[m]
            cost = 2 * rack.y / self.p["v"] + 2 * rack.lift
            self.cache[key] = self._fit(m, lambda p: storage.place(self.w, a, b, rack, cost, p, self.policy, self.seed))
        return rack, self.cache[key]

    def robot_day(self, lay: dict, robots: int, d: int, grow: float = 1.0, close_h: float = CLOSE_H, outages: bool = True,
                  trace: bool = False):
        """Simulate trading day d. Each robot is in repair for the whole day with probability 1 - uptime."""
        p, seed = self.p, self.seed
        rack, loc = self._robot_places(lay, self.w.days[d][:7])
        boxes = boxes_of_day(self.w, d) if grow == 1.0 else self.grown_day(d, grow)
        rng = np.random.default_rng([seed, d, 7])
        out = int(rng.binomial(robots, 1 - p["uptime"])) if outages else 0
        if grow != 1.0:
            loc = add_places(loc, boxes["sku"], rack.n, rng)
        todo = refills_of_day(boxes, p["units_tote"], np.random.default_rng([seed, d]))
        day = Day(boxes, loc, rack, lay, max(1, robots - out), p, [seed, d, 11], todo, trace=trace)
        day.run()
        r = summarise(day, boxes, close_h)
        r.update({"day": self.w.days[d], "robots_in": max(1, robots - out)})
        return (r, day) if trace else r

    def grown_day(self, d: int, factor: float) -> dict:
        """Day d with ``factor`` times the orders. The extra orders are real ones from the trading days of the
        two months around d whose number of lines is closest to day d, at their own time of day. Below 1,
        every order of day d stays with that probability."""
        w = self.w
        lines = w.day_lines()
        near = [q for q in range(max(w.first, d - 30), min(len(w.days), d + 31)) if q != d and lines[q] > 0]
        near.sort(key=lambda q: (abs(int(lines[q]) - int(lines[d])), q))
        rng = np.random.default_rng([self.seed, d, 17])

        def some(q: int, share: float) -> np.ndarray:           # the boxes of day q, or of a random share of its orders
            boxes = np.arange(w.day_ptr[q], w.day_ptr[q + 1])
            if share >= 1:
                return boxes
            ids, inv = np.unique(w.box_order[boxes], return_inverse=True)
            return boxes[(rng.random(len(ids)) < share)[inv]]
        rest, take = factor - 1.0, [some(d, factor)]
        for q in near:
            if rest <= 1e-9:
                break
            take.append(some(q, rest))
            rest -= 1
        pick = np.concatenate(take)
        pick = pick[np.argsort(w.box_t[pick], kind="stable")]
        n = np.diff(w.box_ptr)[pick]
        idx = np.concatenate([np.arange(w.box_ptr[b], w.box_ptr[b + 1]) for b in pick])
        return {"t": w.box_t[pick].tolist(), "ptr": np.r_[0, np.cumsum(n)].tolist(), "sku": w.line_sku[idx].tolist(),
                "qty": w.line_qty[idx].tolist(), "order": w.box_order[pick]}

    def robot_days(self, lay: dict, robots: int, days=None, **kw) -> list[dict]:
        return [self.robot_day(lay, robots, d, **kw) for d in (days if days is not None else self.w.sim_days())]

    def manual_days(self, lay: dict, pickers: int, days=None, policy: str | None = None, grow: float = 1.0) -> list[dict]:
        policy, out = policy or self.policy, []
        for d in days if days is not None else self.w.sim_days():
            m = self.w.days[d][:7]
            key = ("manual", policy, lay["aisles"], lay["bays"], m)
            if key not in self.cache:
                a, b = self.month[m]
                self.cache[key] = self._fit(m, lambda p: manual.place_products(self.w, a, b, lay, p, policy, self.seed))  # noqa: B023
            where, free = self.cache[key]
            boxes = boxes_of_day(self.w, d) if grow == 1.0 else self.grown_day(d, grow)
            if grow != 1.0:
                where = manual.add_places(where, free, boxes["sku"], np.random.default_rng([self.seed, d, 19]))
            r = manual.ManualDay(boxes, where, lay, pickers, self.p, [self.seed, d, 13]).run()
            r["day"] = self.w.days[d]
            out.append(r)
        return out


def add_places(loc: list[list[int]], needed: list[int], n_slots: int, rng) -> list[list[int]]:
    """Orders borrowed from another month may ask for products that have no place yet: give each a free one."""
    missing = sorted({s for s in needed if not loc[s]})
    if not missing:
        return loc
    taken = {q for places in loc for q in places}
    free = rng.permutation([q for q in range(n_slots) if q not in taken]).tolist()
    if len(free) < len(missing):
        raise storage.NoRoom("no free place for borrowed products")
    loc = list(loc)
    for s in missing:
        loc[s] = [int(free.pop())]
    return loc


def pct(x, q) -> float:
    return float(np.percentile(np.asarray(x, dtype=float), q)) if len(x) else 0.0


def report(rows: list[dict], n_days: int | None = None) -> dict:
    """Service numbers of a set of simulated days. If only the busiest days were run, ``n_days`` is the length
    of the whole period and the days that were left out count as passed."""
    n_days = n_days or len(rows)
    fail = [r for r in rows if not r["ok"]]
    orders = np.concatenate([r["order_min"] for r in rows]) if rows else np.zeros(0)
    late = [r["early_done_h"] for r in rows]
    out = {
        "days_simulated": len(rows), "days": n_days, "days_failed": len(fail), "pass_rate": 1 - len(fail) / n_days,
        "failed": [{"day": r["day"], "lines": r["lines"], "done_h": r["early_done_h"]} for r in fail],
        "worst_done_h": max(late), "lines": sum(r["lines"] for r in rows),
        "order_min_median": pct(orders, 50), "order_min_p95": pct(orders, 95),
        "orders_within_60min": float((orders <= 60).mean()),
        "peak_clear_min_median": pct([max(0, r["peak_clear_min"]) for r in rows], 50),
        "peak_clear_min_p95": pct([max(0, r["peak_clear_min"]) for r in rows], 95),
    }
    if rows and "visits" in rows[0]:
        out.update(robot_numbers(rows))
    return out


def robot_numbers(rows: list[dict]) -> dict:
    H = (CLOSE_H - OPEN_H) * 3600
    span = sum(max(H, r["end"]) * r["robots_in"] for r in rows)
    tot = {k: sum(r["robot_seconds"][k] for r in rows) for k in rows[0]["robot_seconds"]}
    work = tot["move"] + tot["handle"] + tot["wait_aisle"] + tot["wait_dock"]
    lines, visits = sum(r["lines_done"] for r in rows), sum(r["visits"] for r in rows)
    n_st = len(rows[0]["picker_busy"])
    picker = sum(sum(r["picker_busy"]) for r in rows)
    return {
        "lines_per_visit": lines / visits, "totes_per_trip": (visits + sum(r["refill_visits"] for r in rows)) / sum(r["trips"] for r in rows),
        "aisles_per_trip": float(np.average([r["aisles_per_trip"] for r in rows], weights=[r["trips"] for r in rows])),
        "robot_busy_share": work / span, "robot_wait_share_of_busy": (tot["wait_aisle"] + tot["wait_dock"]) / work,
        "robot_charge_share": tot["charge"] / span,
        "robot_work_h_per_day": work / 3600 / len(rows),
        "picker_seconds_per_line": picker / lines, "picker_busy_share": picker / sum(max(H, r["end"]) * n_st for r in rows),
        "picker_h_per_day": picker / 3600 / len(rows), "refill_h_per_day": sum(r["refill_busy"] for r in rows) / 3600 / len(rows),
        "waited_for_tote_share": sum(r["blocked"] for r in rows) / visits, "shelf_peak": max(r["shelf_peak"] for r in rows),
    }


def saturation(site: Site, lay: dict, robots: int, days) -> dict:
    """Totes per robot and hour when there is always work: all boxes of the given days wait at opening time."""
    w = site.w
    parts = [boxes_of_day(w, d) for d in days]
    boxes = {"t": [], "ptr": [0], "sku": [], "qty": [], "order": []}
    for q in parts:
        base = boxes["ptr"][-1]
        boxes["ptr"] += [base + v for v in q["ptr"][1:]]
        boxes["sku"] += q["sku"]
        boxes["qty"] += q["qty"]
        boxes["order"] += list(q["order"])
        boxes["t"] += [0.0] * len(q["t"])
    boxes["order"] = np.asarray(boxes["order"])
    rack, loc = site._robot_places(lay, w.days[days[0]][:7])
    p = {**site.p, "run_h": 1e6}                                # charging is handled apart from this test
    day = Day(boxes, loc, rack, lay, robots, p, [site.seed, 5], ())
    marks = []

    def watch(env):
        while True:
            marks.append((env.now, day.visits))
            yield env.timeout(300)

    day.env.process(watch(day.env))
    day.run()
    total = day.visits
    a = next(m for m in marks if m[1] >= 0.1 * total)
    b = next(m for m in marks if m[1] >= 0.8 * total)
    return {"totes_per_robot_h": (b[1] - a[1]) / (b[0] - a[0]) * 3600 / robots, "aisles_per_trip": day.stops / day.trips,
            "totes_per_trip": day.visits / day.trips, "picker_busy": max(s.busy for s in day.stations) / day.env.now}


