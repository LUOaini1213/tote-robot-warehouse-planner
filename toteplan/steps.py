"""The calculation, step by step. Each step reads earlier results and writes one file in results/."""
from __future__ import annotations

import math

import numpy as np

from . import cost, demand, runs, selfcheck
from . import layout as L
from .common import RESULTS, load_params, read_json, write_json
from .jobs import run_jobs
from .planner import ROBOT_UTIL, chargers_for, evaluate, manual_shape, up, verdict

BUSY = 60                       # days simulated while searching; the final plans run on every day
PASS, PASS_BASIC, GROWTH = 0.95, 0.80, 1.5


def load(name: str) -> dict:
    return read_json(RESULTS / f"{name}.json")


# ---- 1. demand -------------------------------------------------------------------------------------
BIG_ORDER = 150


def busiest_hour(w) -> dict:
    """Where the lines of the busiest hour came from."""
    n, hour = np.diff(w.box_ptr), (w.box_t // 3600).astype(int)
    open_ = w.box_t > 0
    key = w.box_day * 100 + hour
    top = int(np.argmax(np.bincount(key[open_], weights=n[open_])))
    here = open_ & (key == top)
    _, inv = np.unique(w.box_order[here], return_inverse=True)
    per = np.bincount(inv, weights=n[here])
    big = per[per >= BIG_ORDER]
    return {"day": w.days[top // 100], "hour": demand.OPEN_H + top % 100, "lines": int(per.sum()), "orders": len(per), "big_orders": len(big),
            "big_share": float(big.sum() / per.sum())}


def step_demand() -> None:
    """What the first year of orders asks for."""
    p = load_params()
    w = demand.prepare("design")
    d = demand.describe(w, p["units_tote"])
    need = demand.storage_need(w, p["cover_days"], p["units_tote"])
    top = max(need, key=lambda r: r["totes"])
    day = demand.month_starts(w)[top["month"]]
    past = demand._range(w, day - demand.RECENT_DAYS, day)
    recent_units = float(w.line_qty[past].sum()) / demand.RECENT_DAYS
    mean_units, mean_lines, H = d["units_per_day"]["mean"], d["lines_per_day"]["mean"], demand.CLOSE_H - demand.OPEN_H
    stock = p["cover_days"] * recent_units / p["units_tote"]
    d["storage"] = {"by_month": need, "busiest_month": top["month"], "totes": top["totes"], "products": top["products"],
                    "positions_needed": runs.positions_needed(w, p)}
    d["inputs"] = {
        "lines_day": mean_lines, "days_year": d["trading_days"], "units_line": d["units_per_line"],
        "peak_1": d["needed_pace"]["p95"] * H / mean_lines, "peak_2": d["needed_pace_two_shifts"]["p95"] * 16 / mean_lines,
        "season_ratio": recent_units / mean_units, "skus": top["products"], "spare_per_sku": (top["totes"] - stock) / top["products"]}
    # the short formula for tote positions against the real count, at other volumes
    d["busiest_hour"] = busiest_hour(w)
    d["storage"]["formula_check"] = []
    for k in (1, 1.5, 2, 3):
        real = max(r["totes"] for r in demand.storage_need(w, p["cover_days"] * k, p["units_tote"]))
        d["storage"]["formula_check"].append({"volume": k, "counted": real, "formula": stock * k + d["inputs"]["spare_per_sku"] * top["products"]})
    write_json(RESULTS / "demand.json", d)


# ---- 2. is the simulation right? -------------------------------------------------------------------
def step_selfcheck() -> None:
    p = load_params()
    rows = [selfcheck.station_wait(p, 0.5, 60_000, False), selfcheck.station_wait(p, 0.7, 60_000, False),
            selfcheck.station_wait(p, 0.5, 60_000, True), selfcheck.station_wait(p, 0.7, 120_000, True),
            selfcheck.people_wait(p, 2, 0.6, 100_000), selfcheck.people_wait(p, 3, 0.7, 150_000)]
    site = runs.Site(demand.prepare("design"), p)
    lay = L.robot_layout(runs.positions_needed(site.w, p), 10, 2, 2, p)
    days = site.busiest(12)
    out = {"queues": rows, "largest_difference": max(abs(r["difference"]) for r in rows),
           "balance": selfcheck.balance(site.robot_days(lay, 6, days))}
    write_json(RESULTS / "selfcheck.json", out)


# ---- 3. the trip formula against the simulation ----------------------------------------------------
FIT = [(8, 4), (10, 6), (12, 8), (16, 12)]
TEST = [(8, 8), (10, 8), (12, 12), (16, 8), (14, 10)]
TEST_OTHER = [("carry", 4), ("v", 1.2), ("v", 1.8), ("acc", 1.0), ("t_fork", 5), ("t_fork", 12), ("t_hand", 6), ("t_hand", 14),
              ("cover_days", 20)]


def step_formula() -> None:
    from .planner import trip_seconds
    base = load_params()
    w = demand.prepare("design")

    def one(aisles, robots, change=None):
        p = {**base, **(change or {})}
        site = runs.Site(w, p)
        days = [d for d in site.busiest(8) if w.days[d].startswith("2010-11")][:2]
        lay = L.robot_layout(runs.positions_needed(w, p), aisles, max(3, math.ceil(robots * 48 / 170)), 2, p)
        sim = runs.saturation(site, lay, robots, days)
        t = trip_seconds(p, aisles, lay["rack_length"])
        f = 3600 * p["carry"] / (t["t_drive"] + t["t_lift"] + t["t_fork"] + t["t_hand"])
        return {"aisles": aisles, "bays": lay["bays"], "robots": robots, "changed": change or {}, "simulated": sim["totes_per_robot_h"],
                "formula": f}

    fit = [one(a, n) for a, n in FIT]
    eta = float(np.mean([r["simulated"] / r["formula"] for r in fit]))
    test = [one(a, n) for a, n in TEST] + [one(10, 8, {k: v}) for k, v in TEST_OTHER]
    for r in fit + test:
        r["error"] = r["formula"] * eta / r["simulated"] - 1
    write_json(RESULTS / "formula.json", {"eta": eta, "fit": fit, "test": test, "largest_test_error": max(abs(r["error"]) for r in test)})


# ---- 4. manual warehouse ---------------------------------------------------------------------------
OTHER_VOLUMES = (0.5, 1.5, 2, 3, 5)


def step_manual() -> None:
    d = load("demand")
    pos = d["storage"]["positions_needed"]
    out = {}
    for policy in ("random", "popular"):
        res = run_jobs([{"kind": "manual", "positions": pos, "pickers": n, "policy": policy} for n in (2, 3, 4)])
        for n, r in zip((2, 3, 4), res):
            r.pop("rows")
            r["pickers"] = n
        ok = next(r for r in res if r["pass_rate"] >= PASS)
        out[policy] = {"by_pickers": res, "chosen": ok}
    lay = manual_shape(pos, load_params())
    out["layout"] = {k: lay[k] for k in ("aisles", "bays", "positions", "rack_width", "rack_length", "hall_w", "hall_d", "area")}
    out["manual_rate"] = out["popular"]["chosen"]["lines_per_hour"]
    out["saving_by_placing"] = 1 - out["random"]["chosen"]["lines_per_hour"] / out["popular"]["chosen"]["lines_per_hour"]
    # more orders need more stock and a bigger building, so people walk further: how fast do they pick then?
    w, p, n = demand.prepare("design"), load_params(), out["popular"]["chosen"]["pickers"]
    jobs = [{"kind": "manual", "positions": runs.positions_needed(w, p, k), "pickers": up(n * k), "policy": "popular", "grow": float(k), "stock": float(k)}
            for k in OTHER_VOLUMES]
    out["by_volume"] = []
    for k, j, r in zip(OTHER_VOLUMES, jobs, run_jobs(jobs)):
        while r["pass_rate"] < PASS:                                        # hold the people to the same service rule as the robots
            j = {**j, "pickers": j["pickers"] + 1}
            r = run_jobs([j])[0]
        out["by_volume"].append({"volume": k, "pickers": j["pickers"], "positions": j["positions"], "area": manual_shape(j["positions"], p)["area"],
                                 **{q: r[q] for q in ("lines_per_hour", "metres_per_line", "lines_per_tour", "pass_rate")}})
    write_json(RESULTS / "manual.json", out)


# ---- 5. search -------------------------------------------------------------------------------------
def inputs(**change) -> dict:
    """Everything evaluate() needs, from the parameter table and earlier results."""
    d, f, m = load("demand"), load("formula"), load("manual")
    x = {**load_params(), **d["inputs"], "eta": f["eta"], "manual_rate": m["manual_rate"], "hits": 1.0, "robot_util": ROBOT_UTIL}
    try:
        x["hits"] = load("search")["hits"]
    except FileNotFoundError:
        pass
    return {**x, **change}


def at_volume(x: dict, k: float) -> dict:
    """The same customer with k times the orders. The people pick at the rate simulated for that volume, not at today's."""
    m = load("manual")
    rate = 1.0 if k == 1 else next(q["lines_per_hour"] for q in m["by_volume"] if q["volume"] == k) / m["manual_rate"]
    return {**x, "lines_day": x["lines_day"] * k, "manual_rate": x["manual_rate"] * rate}


def price_of(x: dict, aisles: int, stations: int, robots: int, positions: int) -> dict:
    """evaluate() with the simulated configuration instead of the formula's own."""
    y = {**x, "aisles": aisles, "stations": stations, "robots": robots, "positions_set": positions}
    return evaluate(y)


def cheapest(table: list[dict], rule: float) -> dict:
    """The selection rule of docs/design_zh.md: lowest cost over the whole life among those that meet the service rule."""
    return min((t for t in table if t["pass_rate"] >= rule), key=lambda t: t["total"])


def step_search() -> None:
    """Which configurations meet the service rule in the first year, and which of them is cheapest?"""
    x = inputs()
    p = load_params()
    pos = load("demand")["storage"]["positions_needed"]
    grid = [(a, 2, n) for a in (8, 10, 12, 14) for n in (6, 7, 8)] + [(10, 2, 5), (10, 2, 4), (10, 1, 7), (10, 3, 6), (10, 3, 7), (10, 3, 5)]
    jobs = [{"kind": "robot", "positions": pos, "aisles": a, "stations": s, "chargers": chargers_for(n, p), "robots": n,
             "busiest": BUSY if n >= 6 and s > 1 else 2 * BUSY} for a, s, n in grid]
    res = run_jobs(jobs)
    table = []
    for (a, s, n), r in zip(grid, res):
        c = price_of(x, a, s, n, pos)
        table.append({"aisles": a, "stations": s, "robots": n, "chargers": chargers_for(n, p), "pass_rate": r["pass_rate"],
                      "days_failed": r["days_failed"], "days_simulated": r["days_simulated"], "worst_done_h": r["worst_done_h"], "area": c["area"],
                      "positions": c["positions"], "invest": c["invest"], "total": c["robot_total"], "lines_per_visit": r["lines_per_visit"]})
    good = cheapest(table, PASS)
    basic = cheapest([t for t in table if t["aisles"] == good["aisles"]], PASS_BASIC)
    hits = next(t for t in table if t is good)["lines_per_visit"]
    # design basis: what each way of reading 'the peak' would have bought
    d = load("demand")
    bases = [("平均一小时", d["lines_per_hour"]["mean"]), ("忙日平摊到 10 小时", d["p95_day_spread_over_hours"]),
             ("忙日来得及做完的速度", d["needed_pace"]["p95"]), ("95 分位的小时", d["lines_per_hour"]["p95"]), ("最忙的一小时", d["lines_per_hour"]["max"])]
    x["hits"] = hits
    basis = []
    for name, flow in bases:
        r = evaluate({**x, "peak_1": flow * 10 / x["lines_day"], "aisles": 0})
        basis.append({"basis": name, "lines_per_hour": flow, "robots": r["robots"], "stations": r["stations"], "aisles": r["aisles"], "invest": r["invest"]})
    todo = [{"kind": "robot", "positions": pos, "aisles": max(good["aisles"], b["aisles"]), "stations": b["stations"],
             "chargers": chargers_for(b["robots"], p), "robots": b["robots"], "busiest": 2 * BUSY if b["robots"] < 6 else BUSY} for b in basis[:4]]
    for b, r in zip(basis, run_jobs(todo)):
        b["pass_rate"] = r["pass_rate"]
    write_json(RESULTS / "search.json", {"rule": {"pass": PASS, "basic": PASS_BASIC}, "table": table, "recommended": good, "basic": basic,
                                         "hits": hits, "basis": basis, "formula_choice": {k: evaluate({**x, "aisles": good["aisles"]})[k]
                                                                                        for k in ("robots", "robots_exact", "stations", "chargers", "rate", "flow", "moves")}})


# ---- 6. three plans --------------------------------------------------------------------------------
def step_growth() -> None:
    """Size the plan that still works with half as many orders again."""
    x, p = inputs(), load_params()
    w = demand.prepare("design")
    pos = runs.positions_needed(w, p, GROWTH)
    a0 = load("search")["recommended"]["aisles"]
    grid = [(a0, 2, 10)] + [(a, 3, n) for a in (a0, a0 + 2, a0 + 4) for n in (9, 10, 11, 12)]
    jobs = [{"kind": "robot", "positions": pos, "aisles": a, "stations": s, "chargers": chargers_for(n, p), "robots": n, "busiest": BUSY,
             "grow": GROWTH, "stock": GROWTH} for a, s, n in grid]
    table = []
    for (a, s, n), r in zip(grid, run_jobs(jobs)):
        c = evaluate({**at_volume(x, GROWTH), "aisles": a, "stations": s, "robots": n})
        table.append({"aisles": a, "stations": s, "robots": n, "chargers": chargers_for(n, p), "pass_rate": r["pass_rate"],
                      "days_failed": r["days_failed"], "positions": c["positions"], "area": c["area"], "total": c["robot_total"]})
    good = cheapest(table, PASS)
    write_json(RESULTS / "growth.json", {"volume": GROWTH, "positions_needed": pos, "table": table, "chosen": good})


def plan_specs() -> dict:
    s, g = load("search"), load("growth")
    pos = load("demand")["storage"]["positions_needed"]
    keep = ("aisles", "stations", "robots", "chargers")
    return {
        "basic": {**{k: s["basic"][k] for k in keep}, "positions": pos, "target": PASS_BASIC, "designed_for": 1.0},
        "recommended": {**{k: s["recommended"][k] for k in keep}, "positions": pos, "target": PASS, "designed_for": 1.0},
        "growth": {**{k: g["chosen"][k] for k in keep}, "positions": g["positions_needed"], "target": PASS, "designed_for": GROWTH},
    }


def _job(spec: dict, **kw) -> dict:
    return {"kind": "robot", **{k: spec[k] for k in ("positions", "aisles", "stations", "chargers", "robots")}, **kw}


def step_plans() -> None:
    """Run the three plans on every day of the first year, with other random seeds, and with more orders."""
    p, specs, out = load_params(), plan_specs(), {}
    full = run_jobs([_job(s) for s in specs.values()])
    seeds = run_jobs([_job(specs["recommended"], seed=k, busiest=BUSY) for k in (2, 3, 4, 5)])
    steps = {"basic": (1.1, 1.2, 1.3), "recommended": (1.1, 1.2, 1.3), "growth": (1.5, 1.6, 1.7, 1.8)}
    grown = {k: run_jobs([_job(specs[k], grow=f, stock=min(f, specs[k]["designed_for"]), busiest=2 * BUSY if k == "basic" else BUSY)
                          for f in steps[k]]) for k in specs}
    for (name, spec), r in zip(specs.items(), full):
        rows = r.pop("rows")
        lay = L.robot_layout(spec["positions"], spec["aisles"], spec["stations"], spec["chargers"], p)
        growth = [{"volume": 1.0, "pass_rate": r["pass_rate"]}] + [{"volume": f, "pass_rate": g["pass_rate"]} for f, g in zip(steps[name], grown[name])]
        if name == "growth":
            growth = growth[1:]
        holds = [g["volume"] for g in growth if g["pass_rate"] >= spec["target"]]
        failed, passed = [q["lines"] for q in rows if not q["ok"]], [q["lines"] for q in rows if q["ok"]]
        out[name] = {**spec, "layout": {k: lay[k] for k in ("aisles", "bays", "levels", "positions", "rack_width", "rack_length", "hall_w", "hall_d",
                                                            "area", "front")},
                     "first_year": r, "growth": growth, "holds_up_to": max(holds) if holds else None,
                     "fewest_lines_failed": min(failed) if failed else None, "most_lines_passed": max(passed),
                     "day_rows": [[q["day"], q["lines"], round(q["early_done_h"], 2), q["ok"]] for q in rows]}
    out["recommended"]["other_seeds"] = [r["pass_rate"] for r in seeds]
    one_less = run_jobs([_job({**specs["recommended"], "robots": specs["recommended"]["robots"] - 1})])[0]
    out["recommended"]["one_robot_less"] = one_less["pass_rate"]
    write_json(RESULTS / "plans.json", out)


# ---- 7. two shifts, bigger volumes -----------------------------------------------------------------
def step_scale() -> None:
    """Does the formula still hold with two shifts, and at two and three times the volume?"""
    x, p = inputs(), load_params()
    w = demand.prepare("design")
    pos = load("demand")["storage"]["positions_needed"]
    a = load("search")["recommended"]["aisles"]
    out = {"two_shifts": [], "volume": []}
    f = evaluate({**x, "shifts": 2, "hours_shift": 8, "aisles": a})
    grid = [(s, n) for s in (1, 2) for n in range(max(2, f["robots"] - 1), f["robots"] + 2)]
    two = [{"kind": "robot", "positions": pos, "aisles": a, "stations": s, "chargers": chargers_for(n, p, 2), "robots": n, "busiest": BUSY,
            "close_h": 24} for s, n in grid]
    res = run_jobs(two)
    single = run_jobs([{**two[1], "chargers": 1}])[0]                   # the formula's fleet with a single plug: is the extra one needed?
    out["two_shifts_one_charger"] = {"robots": two[1]["robots"], "stations": two[1]["stations"], "pass_rate": single["pass_rate"]}
    out["two_shifts_formula"] = {"robots": f["robots"], "stations": f["stations"], "chargers": f["chargers"]}
    for (s, n), r in zip(grid, res):
        c = evaluate({**x, "shifts": 2, "hours_shift": 8, "aisles": a, "stations": s, "robots": n})
        out["two_shifts"].append({"stations": s, "robots": n, "chargers": c["chargers"], "pass_rate": r["pass_rate"], "worst_done_h": r["worst_done_h"], "total": c["robot_total"],
                                  "invest": c["invest"]})
    ok = [t for t in out["two_shifts"] if t["pass_rate"] >= PASS]
    out["two_shifts_chosen"] = min(ok, key=lambda t: t["total"]) if ok else None
    for k, more in ((2, (0, 1, 2, 3)), (3, (0, 1, 2, 3)), (5, (0, 4, 8, 12))):      # how many robots does the simulation want where the formula was never fitted?
        x_k = at_volume(x, k)
        f = evaluate(x_k)
        need = runs.positions_needed(w, p, k)
        tries = [f["robots"] + q for q in more]
        jobs = [{"kind": "robot", "positions": need, "aisles": f["aisles"], "stations": f["stations"], "chargers": chargers_for(n, p), "robots": n,
                 "refills": f["refill_stations"], "busiest": BUSY, "grow": float(k), "stock": float(k)} for n in tries]
        rows = [{"robots": n, "pass_rate": r["pass_rate"], "payback": evaluate({**x_k, "robots": n})["payback"]} for n, r in zip(tries, run_jobs(jobs))]
        enough = next((r for r in rows if r["pass_rate"] >= PASS), None)
        out["volume"].append({"volume": k, "lines_day": x_k["lines_day"], "manual_rate": x_k["manual_rate"], "aisles": f["aisles"], "stations": f["stations"],
                              "refill_stations": f["refill_stations"], "formula_robots": f["robots"],
                              "tries": rows, "enough": enough, "positions_formula": f["positions_needed"], "positions_counted": need})
    write_json(RESULTS / "scale.json", out)


# ---- 8. money --------------------------------------------------------------------------------------
MONEY = ("robots", "stations", "chargers", "positions", "area", "manual_area", "equip", "racks", "invest", "people_h", "manual_h", "robot_labour",
         "manual_labour", "maintenance", "power", "robot_rent", "manual_rent", "robot_year", "manual_year", "saving", "payback", "robot_total",
         "manual_total", "hour_cost")


def step_cost() -> None:
    x, plans, fx = inputs(), load("plans"), load_params()["fx"]
    out = {"plans": {}, "fx": fx}
    for name in ("basic", "recommended", "growth"):
        s = plans[name]
        r = evaluate({**at_volume(x, s["designed_for"]), "aisles": s["aisles"], "stations": s["stations"], "robots": s["robots"], "chargers": s["chargers"]})
        out["plans"][name] = {**{k: r[k] for k in MONEY}, "verdict": verdict(r["payback"], x["life"]), "volume": s["designed_for"]}
    rec = plans["recommended"]
    fixed = {"aisles": rec["aisles"], "stations": rec["stations"], "robots": rec["robots"], "chargers": rec["chargers"]}
    base = {**x, **fixed}
    r = evaluate(base)
    # what each number would have to be, alone, for the investment to come back in 5 years (or within the life)
    span = {"manual_rate": (5, 200), "wage": (12.71, 200), "price_robot": (0, 45000), "rent": (0, 2000), "care_h": (0, 5), "maint": (0, 0.2)}
    out["alone"] = {k: {str(t): cost.needed_value(base, k, lo, hi, t) for t in (5, x["life"])} for k, (lo, hi) in span.items()}
    # rent instead of buy: the most one robot may cost per month without losing against the manual warehouse
    left = r["saving"] + x["maint"] * r["robots"] * x["price_robot"]
    other = ((r["equip"] - r["robots"] * x["price_robot"] + r["racks"]) * (1 + x["install"]) + x["price_software"]) / x["life"]
    out["rent_limit_per_robot_month"] = (left - other) / r["robots"] / 12
    no_rent = evaluate({**base, "rent": 0})
    out["without_space_value"] = {"saving": no_rent["saving"], "payback": no_rent["payback"]}
    # cheap improvement of the manual warehouse
    m = load("manual")
    slow = evaluate({**base, "manual_rate": m["random"]["chosen"]["lines_per_hour"]})
    out["place_best_sellers"] = {"manual_year_random": slow["manual_year"], "manual_year_popular": r["manual_year"],
                                 "saving_per_year": slow["manual_year"] - r["manual_year"], "lines_per_hour_random": m["random"]["chosen"]["lines_per_hour"],
                                 "lines_per_hour_popular": m["popular"]["chosen"]["lines_per_hour"],
                                 "robot_payback_against_random": slow["payback"]}
    write_json(RESULTS / "cost.json", out)


# ---- 9. sensitivity --------------------------------------------------------------------------------
def step_sensitivity() -> None:
    x, m = inputs(), load("manual")
    skip = {"hours_shift", "shifts", "fx", "levels", "shelf_levels", "slots", "t_cv", "walk", "t_line_manual", "t_setup", "cart_boxes", "batch_wait_min",
            "pension_rate", "week_hours"}
    ranges = cost.free_ranges(skip)
    # the manual picking rate is an output of the manual simulation: move its inputs there
    pos = load("demand")["storage"]["positions_needed"]
    from .common import load_param_table
    table = load_param_table()
    rates = {}
    keys = ("t_line_manual", "walk", "t_setup", "cart_boxes", "batch_wait_min", "t_unit")
    jobs = [{"kind": "manual", "positions": pos, "pickers": 4, "policy": "popular", "busiest": 2 * BUSY, "params": {k: v}}
            for k in keys for v in (table[k]["low"], table[k]["high"])]
    ref = run_jobs([{"kind": "manual", "positions": pos, "pickers": 4, "policy": "popular", "busiest": 2 * BUSY}])[0]["lines_per_hour"]
    res = run_jobs(jobs)
    for i, k in enumerate(keys):
        rates[k] = [m["manual_rate"] * res[2 * i + j]["lines_per_hour"] / ref for j in (0, 1)]
    swings = cost.swing(x, {k: v for k, v in ranges.items() if k != "t_unit"})
    base = evaluate(x)
    extra = lambda r: r["robot_total"] - r["manual_total"]  # noqa: E731
    for k in keys:
        a, b = (evaluate({**x, **({k: table[k][side]} if k == "t_unit" else {}), "manual_rate": rate}) for side, rate in zip(("low", "high"), rates[k]))
        swings.append({"key": k, "low": table[k]["low"], "high": table[k]["high"], "robots": [a["robots"], b["robots"]], "payback": [a["payback"], b["payback"]],
                       "extra_cost": [extra(a), extra(b)], "width": abs(extra(a) - extra(b)), "base_extra_cost": extra(base), "manual_rate": rates[k],
                       "part_of": None if k == "t_unit" else "manual_rate"})
    # the picking rate of the people as one number: the public benchmark of 80 to 120 lines per paid hour (S08)
    swings += cost.swing(x, {"manual_rate": (80 / x["paid_ratio"], 120 / x["paid_ratio"])})
    half, twice = at_volume(x, 0.5), at_volume(x, 2)                # another volume means another building, so the people pick at another rate
    swings.append({**cost.compare("lines_day", x, half, twice), "manual_rate": [half["manual_rate"], twice["manual_rate"]]})
    swings.sort(key=lambda r: -r["width"])
    slow, fast = min(min(v) for v in rates.values()), max(max(v) for v in rates.values())
    many = {**ranges, "manual_rate": (slow, fast)}
    slower = twice["manual_rate"] / x["manual_rate"]
    out = {"swings": swings, "robots_base": base["robots"], "manual_rate_range": [slow, fast],
           "all_at_once": cost.draw_many(x, many, 4000, 11, integers=("carry",)),
           "all_at_once_even": cost.draw_many(x, many, 4000, 11, integers=("carry",), even=True), "all_at_once_inputs": len(many),
           "all_at_once_double_volume": cost.draw_many(twice, {**many, "manual_rate": (slow * slower, fast * slower)}, 4000, 11, integers=("carry",))}
    # when would it be worth it? picking rate of the people x volume, for one and two shifts
    vol, rate = (0.5, 1, 1.5, 2, 3), (40, 50, 60, 80, 100, 120, 140)
    grid = {}
    for name, sh in (("one_shift", {}), ("two_shifts", {"shifts": 2, "hours_shift": 8})):
        grid[name] = [[evaluate({**x, **sh, "lines_day": x["lines_day"] * v, "manual_rate": q})["payback"] for v in vol] for q in rate]
    out["grid"] = {"volumes": vol, "lines_day": [x["lines_day"] * v for v in vol], "manual_rates": rate, "payback": grid}
    # favourable conditions, added one after another
    ladder, y = [], dict(x)
    ladder.append({"what": "现在的样子", **_brief(y)})
    for what, ch in (("单量涨到 3 倍（仓变大，人工也变慢）", at_volume(x, 3)), ("再改成两班", {"shifts": 2, "hours_shift": 8}),
                     ("再加上人工一小时只能拣 60 行（仓大、走路多）", {"manual_rate": 60})):
        y = {**y, **ch}
        ladder.append({"what": what, **_brief(y)})
    out["ladder"] = ladder
    out["simulated_only"] = {"note": "拣货台同时开的箱数、时间波动只影响仿真"}
    write_json(RESULTS / "sensitivity.json", out)


def _brief(x: dict) -> dict:
    r = evaluate(x)
    return {k: r[k] for k in ("robots", "stations", "invest", "saving", "payback")} | {"lines_day": x["lines_day"], "verdict": verdict(r["payback"], x["life"])}


# ---- 10. the second year, opened once --------------------------------------------------------------
def step_check_year() -> None:
    p, specs = load_params(), plan_specs()
    pos = load("demand")["storage"]["positions_needed"]
    w = demand.prepare("check")
    d = demand.describe(w, p["units_tote"])
    need = demand.storage_need(w, p["cover_days"], p["units_tote"])
    n_manual = load("manual")["popular"]["chosen"]["pickers"]
    res = run_jobs([_job(s, part="check") for s in specs.values()] + [{"kind": "manual", "positions": pos, "pickers": n_manual, "policy": "popular", "part": "check"}])
    out = {"demand": {k: d[k] for k in ("from", "to", "trading_days", "orders", "lines", "lines_per_day", "lines_per_hour", "needed_pace", "p95_day_spread_over_hours",
                                        "busiest_day", "units_per_line", "products_sold")},
           "totes_needed_peak": max(need, key=lambda r: r["totes"]), "plans": {}}
    for (name, spec), r in zip([*specs.items(), ("manual", {"target": PASS, "pickers": n_manual})], res):
        rows = r.pop("rows")
        r["met"] = r["pass_rate"] >= spec["target"]
        r["target"] = spec["target"]
        months = {}
        for q in rows:
            months.setdefault(q["day"][:7], [0, 0])
            months[q["day"][:7]][0] += 1
            months[q["day"][:7]][1] += not q["ok"]
        r["failed_by_month"] = {k: v for k, v in months.items() if v[1]}
        out["plans"][name] = r
    # a day can be late with few lines too: how many of them came in the last hour before the cut-off?
    fewest = load("plans")["recommended"]["fewest_lines_failed"]
    n, end = np.diff(w.box_ptr), (demand.CUTOFF_H - demand.OPEN_H) * 3600
    last_hour = (w.box_t >= end - 3600) & (w.box_t < end)
    out["late_with_few_lines"] = [{**q, "lines_last_hour": int(n[last_hour & (w.box_day == w.days.index(q["day"]))].sum())}
                                  for q in out["plans"]["recommended"]["failed"] if q["lines"] < fewest]
    write_json(RESULTS / "check_year.json", out)


STEPS = {"demand": step_demand, "selfcheck": step_selfcheck, "formula": step_formula, "manual": step_manual, "search": step_search,
         "growth": step_growth, "plans": step_plans, "scale": step_scale, "cost": step_cost, "sensitivity": step_sensitivity,
         "check_year": step_check_year}
