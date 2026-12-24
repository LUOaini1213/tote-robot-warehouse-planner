"""The committed results keep the promises made in docs/design_zh.md before anything was calculated."""
import pytest

from toteplan import steps
from toteplan.common import ORDERS, SPLIT_DAY
from toteplan.planner import evaluate, verdict


def test_simulation_agrees_with_queueing_formulas():
    r = steps.load("selfcheck")
    assert len(r["queues"]) == 6 and r["largest_difference"] <= 0.05
    for q in r["queues"]:
        if "one_by_one_s" in q:
            assert q["simulated_s"] == pytest.approx(q["one_by_one_s"], rel=1e-4)
    assert r["balance"]["lines_missing"] == 0 and r["balance"]["robot_seconds_missing"] < 1e-3


def test_trip_formula_on_settings_it_was_not_fitted_to():
    r = steps.load("formula")
    assert len(r["test"]) >= 14 and r["largest_test_error"] <= 0.15
    fitted = {(q["aisles"], q["robots"], str(q["changed"])) for q in r["fit"]}
    assert not fitted & {(q["aisles"], q["robots"], str(q["changed"])) for q in r["test"]}


def test_plans_were_chosen_by_the_rule():
    s, p, d = steps.load("search"), steps.load("plans"), steps.load("demand")
    assert d["to"] < SPLIT_DAY
    ok = [t for t in s["table"] if t["pass_rate"] >= 0.95]
    assert s["recommended"] == min(ok, key=lambda t: t["total"])
    assert s["basic"]["pass_rate"] >= 0.80 and s["basic"]["total"] < s["recommended"]["total"]
    assert p["recommended"]["first_year"]["pass_rate"] >= 0.95 and p["basic"]["first_year"]["pass_rate"] >= 0.80
    assert p["growth"]["growth"][0]["volume"] == 1.5 and p["growth"]["growth"][0]["pass_rate"] >= 0.95
    for k in ("basic", "recommended", "growth"):
        assert p[k]["layout"]["positions"] >= p[k]["positions"]


def test_the_selection_rule_itself():
    row = lambda name, ok, total: {"name": name, "pass_rate": ok, "total": total}  # noqa: E731
    t = [row("cheap but late", 0.9499, 1), row("just enough", 0.95, 5), row("better and dearer", 0.99, 6), row("basic", 0.80, 2), row("too late", 0.79, 0)]
    assert (steps.PASS, steps.PASS_BASIC) == (0.95, 0.80)                # fixed in the design note
    assert steps.cheapest(t, steps.PASS)["name"] == "just enough" and steps.cheapest(t[1:], steps.PASS_BASIC)["name"] == "basic"
    for name in ("search", "growth"):
        r = steps.load(name)
        assert steps.cheapest(r["table"], steps.PASS) == r["recommended" if name == "search" else "chosen"]


def test_every_day_of_both_years_was_simulated_for_the_final_plans():
    p, c = steps.load("plans"), steps.load("check_year")
    for k in ("basic", "recommended", "growth"):
        assert p[k]["first_year"]["days_simulated"] == p[k]["first_year"]["days"] == 299 == len(p[k]["day_rows"])
        assert c["plans"][k]["days_simulated"] == c["plans"][k]["days"] == c["demand"]["trading_days"]
        assert c["plans"][k]["met"] == (c["plans"][k]["pass_rate"] >= c["plans"][k]["target"])
    assert c["demand"]["from"] == SPLIT_DAY


def test_money_follows_from_the_plan():
    x, c, p = steps.inputs(), steps.load("cost"), steps.load("plans")
    for k in ("basic", "recommended", "growth"):
        s = p[k]
        r = evaluate({**steps.at_volume(x, s["designed_for"]), "aisles": s["aisles"], "stations": s["stations"], "robots": s["robots"], "chargers": s["chargers"]})
        assert c["plans"][k]["payback"] == pytest.approx(r["payback"], rel=1e-5)
        assert c["plans"][k]["invest"] == pytest.approx(r["invest"], rel=1e-5) and c["plans"][k]["verdict"] == verdict(r["payback"], x["life"])
        assert c["plans"][k]["area"] == pytest.approx(s["layout"]["area"], rel=1e-5)


def test_people_pick_more_slowly_when_the_warehouse_grows_with_the_volume():
    """The payback at another volume must not use today's picking rate: the building is bigger there and people walk further."""
    m, s, x = steps.load("manual"), steps.load("scale"), steps.inputs()
    by = {q["volume"]: q for q in m["by_volume"]}
    assert m["manual_rate"] > by[1.5]["lines_per_hour"] > by[2]["lines_per_hour"] > by[3]["lines_per_hour"] > 90
    assert m["layout"]["area"] < by[1.5]["area"] < by[2]["area"] < by[3]["area"] and all(q["pass_rate"] >= 0.95 for q in by.values())
    for q in s["volume"]:
        assert q["manual_rate"] == pytest.approx(by[q["volume"]]["lines_per_hour"], rel=1e-5)
        for t in q["tries"]:
            r = evaluate({**x, "lines_day": x["lines_day"] * q["volume"], "manual_rate": q["manual_rate"], "robots": t["robots"]})
            assert t["payback"] == pytest.approx(r["payback"], rel=1e-5)
    swing = next(q for q in steps.load("sensitivity")["swings"] if q["key"] == "lines_day")
    assert swing["manual_rate"] == pytest.approx([by[0.5]["lines_per_hour"], by[2]["lines_per_hour"]], rel=1e-5)


def test_two_shifts_are_paid_for_as_they_were_simulated():
    s, x, a = steps.load("scale"), steps.inputs(), steps.load("search")["recommended"]["aisles"]
    for t in s["two_shifts"]:
        r = evaluate({**x, "shifts": 2, "hours_shift": 8, "aisles": a, "stations": t["stations"], "robots": t["robots"]})
        assert t["chargers"] == r["chargers"] and t["invest"] == pytest.approx(r["invest"], rel=1e-5)
    assert s["two_shifts_one_charger"]["pass_rate"] < 0.95 <= s["two_shifts_chosen"]["pass_rate"]


def test_robot_hours_in_the_power_bill_match_the_simulated_ones():
    """The formula takes 70% of the best rate for a normal day; the simulation of all 299 days has to agree within 10%."""
    s = steps.load("plans")["recommended"]
    r = evaluate(steps.inputs(aisles=s["aisles"], stations=s["stations"], robots=s["robots"]))
    assert r["work_h_day"] == pytest.approx(s["first_year"]["robot_work_h_per_day"], rel=0.10)


def test_simulating_some_days_again_gives_the_committed_numbers():
    """The results in the repository belong to the code in the repository."""
    from toteplan import layout
    from toteplan.jobs import site_for
    plan, check = steps.load("plans")["recommended"], steps.load("check_year")["plans"]["recommended"]
    rows = {r[0]: r for r in plan["day_rows"]}
    late = {r["day"]: r["done_h"] for r in check["failed"]}
    for part, days in (("design", ["2010-03-19", "2010-11-04", "2010-11-29"]), ("check", [min(late), max(late)])):
        site, p = site_for({"part": part})
        lay = layout.robot_layout(plan["positions"], plan["aisles"], plan["stations"], plan["chargers"], p)
        for day in days:
            r = site.robot_day(lay, plan["robots"], site.w.days.index(day))
            if part == "design":
                assert [r["lines"], round(r["early_done_h"], 2), r["ok"]] == rows[day][1:], day
            else:
                assert r["early_done_h"] == pytest.approx(late[day], rel=1e-5) and not r["ok"], day


def test_demand_facts_counted_another_way():
    """Plain loops over the committed files; no code shared with toteplan.demand."""
    import csv
    import gzip
    from bisect import bisect_right
    from collections import Counter, defaultdict
    with gzip.open(ORDERS / "orders.csv.gz", "rt", encoding="utf-8") as f:
        when = {r["order"]: r["time"] for r in csv.DictReader(f) if r["time"] < SPLIT_DAY}
    days = sorted({t[:10] for t in when.values()})
    lines, units, hours, orders, bulk, bulk_units, total, came = Counter(), 0, Counter(), defaultdict(set), 0, 0, 0, defaultdict(list)
    with gzip.open(ORDERS / "lines.csv.gz", "rt", encoding="utf-8") as f:
        next(f)
        for row in f:
            order, _, qty = row.split(",")
            if order not in when:
                continue
            day, clock, qty = when[order][:10], when[order][11:16], int(qty)
            if clock >= "18:00":                                      # picked on the next trading day
                k = bisect_right(days, day)
                if k == len(days):
                    continue
                day = days[k]
                clock = "00:00"                                       # waiting when the doors open
            total += 1
            if qty >= 60:
                bulk, bulk_units = bulk + 1, bulk_units + qty
                continue
            lines[day] += 1
            units += qty
            orders[day].add(order)
            came[day].append(max(0.0, int(clock[:2]) + int(clock[3:]) / 60 - 8))
            if "08:00" < clock < "18:00":
                hours[day, clock[:2]] += 1
    d, n = steps.load("demand"), sum(lines.values())
    assert (len(days), n, max(lines.values()), max(hours.values())) == (d["trading_days"], d["lines"], d["lines_per_day"]["max"], d["lines_per_hour"]["max"])
    assert n / len(days) == pytest.approx(d["lines_per_day"]["mean"], rel=1e-5) and units / n == pytest.approx(d["units_per_line"], rel=1e-5)
    pace = []                                                         # lines still to come by 16:00, over the hours left until 17:40
    for t in came.values():
        t = sorted(v for v in t if v <= 8)
        pace.append(max((len(t) - i) / (10 - 1 / 3 - v) for i, v in enumerate(t)))
    pace.sort()
    at = 0.95 * (len(pace) - 1)
    assert pace[int(at)] + (at % 1) * (pace[int(at) + 1] - pace[int(at)]) == pytest.approx(d["needed_pace"]["p95"], rel=1e-5)
    assert sum(map(len, orders.values())) / len(days) == pytest.approx(d["orders_per_day"]["mean"], rel=1e-5)
    assert bulk / total == pytest.approx(d["bulk_line_share"], rel=1e-5) and bulk_units / (bulk_units + units) == pytest.approx(d["bulk_unit_share"], rel=1e-5)
