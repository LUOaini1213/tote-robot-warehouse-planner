import pytest
from test_planner import x

from toteplan import cost
from toteplan.planner import evaluate


def test_needed_value_really_gives_that_payback():
    base = x()
    wage = cost.needed_value(base, "wage", 12, 300, 5)
    assert evaluate({**base, "wage": wage})["payback"] == pytest.approx(5, rel=1e-6)
    assert cost.needed_value(base, "wage", 12, 12.5, 5) is None


def test_swing_moves_one_thing_at_a_time():
    base = x()
    rows = {r["key"]: r for r in cost.swing(base, {"wage": (13, 30), "rent": (42, 120)})}
    a = evaluate({**base, "wage": 30})
    assert rows["wage"]["extra_cost"][1] == pytest.approx(a["robot_total"] - a["manual_total"])
    assert rows["wage"]["payback"][1] < rows["wage"]["payback"][0]
    assert rows["rent"]["robots"][0] == rows["rent"]["robots"][1]


def test_drawing_all_at_once():
    base = x()
    a = cost.draw_many(base, {"wage": (12.71, 18), "price_robot": (17000, 45000)}, 200, 1)
    b = cost.draw_many({**base, "wage": 60, "manual_rate": 40}, {"wage": (50, 90)}, 200, 1)
    assert a["within_5_years"] <= a["within_life"] <= 1 and a["within_5_years"] == 0
    assert b["within_life"] == 1.0
