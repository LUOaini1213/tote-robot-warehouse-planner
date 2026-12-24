import math

import pytest
from helpers import params

from toteplan import layout, planner


def x(**change):
    return {**params(), "lines_day": 1500, "peak_1": 2.0, "peak_2": 1.8, "season_ratio": 1.4, "units_line": 7, "skus": 3000, "spare_per_sku": 0.7,
            "days_year": 300, "eta": 1.0, "hits": 1.0, "robot_util": 0.85, "manual_rate": 120, **change}


def test_labour_cost_by_hand():
    # 12.71 x 40 h x 52 weeks = 26436.80; NI 15% above 5000 = 3215.52; pension 3% above 6240 = 605.90; 46.4 weeks worked
    assert planner.labour_cost(params()) == pytest.approx((26436.80 + 3215.52 + 605.904) / 1856, rel=1e-6)


def test_round_up_forgives_dust():
    assert [planner.up(v) for v in (3.0, 3.0000000000001, 3.01, 0.2)] == [3, 3, 4, 1]


def test_mean_lift_height():
    # nine levels 0.42 m apart: distances 4 3 2 1 0 1 2 3 4 from the middle one
    assert planner.lift_mean(9, 0.42) == pytest.approx(0.42 * 20 / 9)
    assert planner.lift_mean(8, 0.42) == pytest.approx(0.42 * (3.5 + 2.5 + 1.5 + 0.5) * 2 / 8)


def test_one_trip_by_hand():
    p = x()
    t = planner.trip_seconds(p, 10, 17.5)
    # one aisle with six stops: 2 x (1.5 + 17.5 x 6/7) m; front lane 2 x (25/3 + 2) m; eight moves with 3 s of speeding up and slowing down
    metres = 2 * (1.5 + 15) + 2 * (25 / 3 + 2)
    assert t["metres"] == pytest.approx(metres)
    assert t["t_drive"] == pytest.approx(metres / 1.5 + 8 * 3)
    assert t["t_fork"] == 2 * 6 * 8 and t["t_hand"] == 2 * 6 * 10
    assert t["t_lift"] == pytest.approx(4 * 6 * (0.42 * 20 / 9) / 0.5)


def test_flow_robots_and_stations_by_hand():
    r = planner.evaluate(x(aisles=10))
    assert r["flow"] == pytest.approx(300)
    assert r["moves"] == pytest.approx(300 + 1500 * 7 / 60 * 2 / 10)
    assert r["robots_exact"] == pytest.approx(r["moves"] / (r["rate"] * 0.95 * (1 - (3 / 4.5) / 10)))
    assert r["robots"] == math.ceil(r["robots_exact"] / 0.85)
    assert r["t_station"] == pytest.approx(5 + 8 + 0.5 * 6) and r["stations"] == math.ceil(300 * 16 / 3600 / 0.85)
    assert r["chargers"] == math.ceil(r["robots"] * 2 / 9)


def test_two_shifts_need_one_more_charger():
    one, two = planner.evaluate(x(robots=4)), planner.evaluate(x(robots=4, shifts=2, hours_shift=8))
    assert one["chargers"] == 1 and two["chargers"] == 2
    assert two["equip"] - one["equip"] == params()["price_charger"] + (two["stations"] - one["stations"]) * params()["price_station"]


def test_refill_stations_grow_with_the_volume():
    # 175 totes a day, twice that on a busy day, 45 s each, ten hours, 85% busy: 0.51 of a person
    assert [planner.evaluate(x(lines_day=1500 * k))["refill_stations"] for k in (1, 1.9, 2, 4)] == [1, 1, 2, 3]


def test_money_by_hand():
    r = planner.evaluate(x(aisles=10, robots=7, stations=2, chargers=2))
    p = params()
    equip = 7 * p["price_robot"] + 3 * p["price_station"] + 2 * p["price_charger"]
    assert r["equip"] == equip
    assert r["invest"] == pytest.approx((equip + r["positions"] * p["price_position"]) * 1.15 + 80000)
    assert r["maintenance"] == pytest.approx(0.08 * equip + 0.15 * 80000)
    assert r["power"] == pytest.approx((1500 + 175) / (0.7 * r["rate"]) * 300 * 0.54 * 0.2418)
    hours = (1500 / 120 + 175 * 75 / 3600) / 0.85
    assert r["manual_labour"] == pytest.approx(hours * 300 * r["hour_cost"])
    assert r["saving"] == pytest.approx(r["manual_labour"] + r["manual_rent"] - r["robot_labour"] - r["robot_rent"] - r["maintenance"] - r["power"])
    assert r["payback"] == pytest.approx(r["invest"] / r["saving"])


def test_no_saving_means_never():
    assert planner.evaluate(x(manual_rate=1000))["payback"] == math.inf


def test_directions():
    base = planner.evaluate(x())
    assert planner.evaluate(x(lines_day=3000))["robots"] > base["robots"]
    assert planner.evaluate(x(t_fork=12))["robots"] >= base["robots"]
    two = planner.evaluate(x(shifts=2, hours_shift=8))
    assert two["robots"] < base["robots"] and two["robot_labour"] > base["robot_labour"]
    assert planner.evaluate(x(wage=20))["payback"] < base["payback"]
    assert planner.evaluate(x(cover_days=20))["positions"] > base["positions"]


def test_verdict_lines_were_fixed_in_the_design_note():
    assert [planner.verdict(v, 8) for v in (5.0, 5.1, 8.0, 8.1, math.inf)] == ["值得买", "看条件", "看条件", "不建议买", "不建议买"]


def test_building_dimensions():
    p = params()
    a = layout.robot_layout(5951, 10, 2, 2, p)
    assert (a["bays"], a["positions"]) == (7, 6300) and a["aisle_pitch"] == pytest.approx(2.5)
    assert a["hall_w"] == pytest.approx(27) and a["hall_d"] == pytest.approx(17.5 + 1 + 4 + 5) and a["area"] == pytest.approx(27 * 27.5)
    m = layout.manual_layout(5951, 11, p)
    assert m["positions"] >= 5951 and m["area"] == pytest.approx((11 * 2.7 + 2) * (m["bays"] * 2.5 + 8))
    r = planner.evaluate(x(aisles=10, stations=2, chargers=2))
    b = layout.robot_layout(r["positions_needed"], 10, 2, 2, p)
    assert r["area"] == pytest.approx(b["area"]) and r["positions"] == b["positions"]
