"""The committed results keep the promises made in docs/design_zh.md before anything was calculated."""
import pytest

from toteplan import steps
from toteplan.common import SPLIT_DAY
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
        r = evaluate({**x, "aisles": s["aisles"], "stations": s["stations"], "robots": s["robots"], "chargers": s["chargers"],
                      "lines_day": x["lines_day"] * s["designed_for"]})
        assert c["plans"][k]["invest"] == pytest.approx(r["invest"], rel=1e-5) and c["plans"][k]["verdict"] == verdict(r["payback"], x["life"])
        assert c["plans"][k]["area"] == pytest.approx(s["layout"]["area"], rel=1e-5)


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
