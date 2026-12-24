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
