import math

import numpy as np
import pytest
from helpers import boxes, params, small_site, work

from toteplan import layout, runs, selfcheck, simulate
from toteplan.replay import Filmed


def move(d, v=1.5, a=0.5):
    return d / v + v / a if d >= v * v / a else 2 * math.sqrt(d / a)


def run(rows, robots=1, refills=(), kind=simulate.Day, site=None, **change):
    p = params(**change)
    lay, rack, loc = small_site(p, **(site or {}))
    b = boxes(rows)
    d = kind(b, loc, rack, lay, robots, p, 1, refills)
    d.run()
    return d, simulate.summarise(d, b), lay, rack


def test_one_line_by_hand():
    """One robot, one line: drive to the aisle, in, take the tote, out, to the station, put it down, pick."""
    d, r, lay, rack = run([(0, 1, [(37, 3)])])
    start = lay["front"] * 0.5                                        # one robot waits in the middle
    ax, y = lay["aisle_x"][rack.aisle[37]], rack.y[37]
    t = move(abs(ax - start) + 2.0) + move(y + 1.5) + 8 + rack.lift[37] + move(y + 1.5)
    t += move(abs(lay["station_x"][0] - ax) + 2.0) + 10 + 5 + 8 + 0.5 * 2
    assert d.finish == [pytest.approx(t)]
    assert r["visits"] == 1 and d.totes_out == 0


def test_lift_time_is_there_and_back():
    p = params()
    _, rack, _ = small_site(p)
    top = rack.lift[rack.level == 8][0]
    assert top == pytest.approx(2 * 4 * 0.42 / 0.5)


def test_same_product_for_two_boxes_needs_one_tote():
    _, r, _, _ = run([(0, 1, [(5, 1)]), (0, 2, [(5, 1), (90, 1)])])
    assert r["lines_done"] == 3 and r["visits"] == 2


def test_only_tote_is_out_so_the_other_station_waits():
    rows = [(0, 1, [(5, 1)]), (0, 2, [(5, 1)])]
    d, r, _, _ = run(rows, robots=2, site={"stations": 2, "positions": 400})
    assert r["blocked"] == 1 and r["visits"] == 2
    assert abs(d.finish[0] - d.finish[1]) > 30                        # the second waits for the tote to come back


def busy_day(n=140, robots=4, **kw):
    rng = np.random.default_rng(5)
    rows = [(float(t), i, [(int(s), int(rng.integers(1, 9))) for s in rng.choice(250, 5, replace=False)])
            for i, t in enumerate(np.sort(rng.uniform(0, 7200, n)))]
    return run(rows, robots=robots, refills=rng.choice(250, 12, replace=False).tolist(), site={"stations": 2, "positions": 270, "chargers": 2}, **kw)


def test_everything_that_comes_in_goes_out():
    d, r, _, rack = busy_day()
    assert r["lines_done"] == 140 * 5 and min(d.finish) > 0 and d.totes_out == 0 and not d.empty
    slots = [s for sku in range(rack.n) for s in d.places(sku)]
    assert sorted(slots) == list(range(rack.n))                       # every tote back, one per slot, none lost or doubled
    assert r["refill_visits"] == 12
    assert r["clock_gap"] < 1e-6                                      # each robot's time adds up to the length of the day


def test_two_refill_stations_share_the_work():
    p = params(t_refill=1500)                                         # one tote every 810 s, 1500 s of work each: too much for one
    ends = []
    for n in (1, 2):
        lay = layout.robot_layout(270, 3, 1, 1, p, refills=n)
        _, rack, loc = small_site(p, positions=270)
        d = simulate.Day(boxes([(0, 1, [(5, 1)])]), loc, rack, lay, 3, p, 1, list(range(100, 140)))
        d.run()
        assert d.refill_visits == 40 and sum(s.busy for s in d.refills) == pytest.approx(40 * 1500) and min(s.busy for s in d.refills) > 0
        ends.append(d.env.now)
    assert ends[0] > 1.5 * ends[1]


def test_one_robot_per_aisle_two_per_station():
    d, _, _, _ = busy_day(robots=6, kind=Filmed)
    inside, docked = [], []
    for i, path in enumerate(d.trace):
        for a, b in zip(path, path[1:]):
            if b[0] > a[0] and a[1] == b[1]:
                if max(a[2], b[2]) > 0:
                    inside.append((round(a[1], 3), a[0], b[0], i))
                elif a[2] == b[2] == -simulate.STATION_GAP:
                    docked.append((round(a[1], 3), a[0], b[0], i))
    assert len(inside) > 100
    for x in {q[0] for q in inside}:
        spans = sorted(q[1:] for q in inside if q[0] == x)
        for (_, e0, i0), (s1, _, i1) in zip(spans, spans[1:]):
            assert i0 == i1 or s1 >= e0 - 1e-6, f"two robots in the aisle at x = {x}"
    # the replay on the page: 1 = driving, 2 = moving totes, 3 = waiting. The seconds must be those the simulation booked
    for state, kinds in ((1, ("move",)), (2, ("handle",)), (3, ("wait_aisle", "wait_dock"))):
        seen = sum(min(b, d.env.now) - a for _, s, a, b in d.film if s == state)
        assert seen == pytest.approx(sum(q[k] for q in d.acct for k in kinds), rel=0.02), state


def test_robots_must_charge():
    _, r, _, _ = busy_day(robots=2, run_h=0.5, charge_h=0.5)
    assert r["robot_seconds"]["charge"] > 1800
    _, q, _, _ = busy_day(robots=2)
    assert r["end"] > q["end"]                                        # charging costs time


def test_a_day_always_ends_even_with_tiny_batteries_and_one_charger():
    """Once an idle robot kept the only plug while a flat one waited for it, and nobody moved any more."""
    for seed in range(25):
        rng = np.random.default_rng(seed)
        rows = [(float(t), i, [(int(s), 2) for s in rng.choice(250, 3, replace=False)]) for i, t in enumerate(np.sort(rng.uniform(0, 20000, 25)))]
        d, r, _, _ = run(rows, robots=3, refills=[1, 2, 3, 4], site={"positions": 270, "chargers": 1}, run_h=0.25, charge_h=0.25)
        assert r["lines_done"] == 75 and r["refill_visits"] == 4


def test_an_idle_robot_gives_up_its_plug():
    p = params()
    lay, rack, loc = small_site(p, positions=270, chargers=1)
    d = simulate.Day(boxes([(9000, 1, [(5, 1)])]), loc, rack, lay, 3, p, 1)
    d.env.run(until=10)                                               # nobody has work yet: three robots asleep, all full, no plug taken
    d.asleep[1] = (0.0, True, 100.0)
    d.chargers.request()
    d.free_a_plug()
    assert [q.triggered for q in d.nap] == [False, True, False] and d.nap[1] not in d.sleeping


def test_borrowed_products_get_a_free_place():
    loc = runs.add_places([[0], [], [2], []], [1, 0, 3, 1], 5, np.random.default_rng(1))
    assert loc[0] == [0] and sorted(loc[1] + loc[3] + [0, 2]) == sorted({*loc[1], *loc[3], 0, 2}) and len(loc[1]) == len(loc[3]) == 1


def test_more_robots_finish_earlier():
    assert busy_day(robots=6)[1]["all_done_h"] < busy_day(robots=2)[1]["all_done_h"]


def test_station_wait_matches_the_queueing_formula():
    p = params()
    for random_times in (False, True):
        r = selfcheck.station_wait(p, 0.6, 8_000, random_times)
        assert r["simulated_s"] == pytest.approx(r["one_by_one_s"], rel=1e-5)       # same customers, worked out one by one
        assert abs(r["difference"]) < 0.15                                          # few customers, so only roughly the long-run formula


def test_formulas_used_for_the_check():
    assert selfcheck.erlang_c_wait(0.5, 1.0, 1) == pytest.approx(1.0)               # M/M/1: rho / (mu - lambda)
    assert selfcheck.mg1_wait(0.5, 1.0, 1.0) == pytest.approx(1.0) and selfcheck.mg1_wait(0.5, 1.0, 0.0) == pytest.approx(0.5)
    assert selfcheck.erlang_c_wait(2.0, 1.0, 3) == pytest.approx(4 / 9)             # textbook value


def test_service_rule():
    t, n, order = np.array([0.0, 8 * 3600, 8 * 3600 + 1]), np.array([4, 5, 6]), np.array([1, 1, 2])
    on_time = simulate.service_numbers(t, n, np.array([100.0, 10 * 3600, 11 * 3600]), order)
    assert on_time["ok"] and on_time["early_done_h"] == 18 and on_time["all_done_h"] == 19 and on_time["late_lines"] == 0
    late = simulate.service_numbers(t, n, np.array([100.0, 10 * 3600 + 1, 11 * 3600]), order)
    assert not late["ok"] and late["late_lines"] == 5
    assert simulate.service_numbers(t, n, np.array([100.0, 10 * 3600 + 1, 11 * 3600]), order, close_h=24)["ok"]
    assert late["order_min"] == [pytest.approx(600 + 1 / 60), pytest.approx((3 * 3600 - 1) / 60)]
    assert late["peak_hour"] == 16 and late["peak_lines"] == 11 and late["peak_clear_min"] == pytest.approx(120)


def _year():
    rng = np.random.default_rng(3)
    rows = []
    for d in range(1, 29):
        for k in range(int(rng.integers(3, 9))):
            rows.append((len(rows), f"2010-02-{d:02d} {8 + k}:15", [(int(s), 2) for s in rng.choice(60, 4, replace=False)]))
    return work(rows)


def test_a_grown_day_is_made_of_real_orders():
    w = _year()
    site = runs.Site(w, params())
    d = 12
    same, more, twice = (site.grown_day(d, f) for f in (1.0, 1.5, 2.0))
    base = simulate.boxes_of_day(w, d)
    assert same["sku"] == base["sku"] and same["t"] == base["t"]
    assert set(base["order"]) <= set(more["order"]) and len(base["order"]) <= len(more["order"]) <= len(twice["order"])
    for q in range(28):
        ids = site.grown_day(q, 2.0)["order"]
        assert len(set(ids)) == len(ids)                              # one box per order here, and no order twice
    lines = w.day_lines()
    assert len(twice["sku"]) == lines[d] + min((int(lines[q]) for q in range(28) if q != d), key=lambda v: abs(v - lines[d]))
    assert all(a <= b for a, b in zip(more["t"], more["t"][1:]))
    halves = [site.grown_day(q, 0.5)["order"] for q in range(28)]     # below 1: some of the day's own orders, about half in the long run
    days = [simulate.boxes_of_day(w, q)["order"] for q in range(28)]
    assert all(set(a) <= set(b) for a, b in zip(halves, days)) and 0.4 < sum(map(len, halves)) / sum(map(len, days)) < 0.6


def test_report_counts_unsimulated_days_as_passed():
    row = {"ok": True, "day": "x", "lines": 10, "early_done_h": 12.0, "order_min": [5.0], "peak_clear_min": 0.0}
    r = runs.report([row, {**row, "ok": False, "early_done_h": 20.0}], n_days=10)
    assert r["pass_rate"] == pytest.approx(0.9) and r["days_failed"] == 1 and r["worst_done_h"] == 20.0
