import numpy as np
import pytest
from helpers import params, small_site, work

from toteplan import runs, storage


def month():
    rows = [(d * 10 + k, f"2010-03-{d + 1:02d} 0{8 + k % 2}:30", [(k, 3)]) for d in range(20) for k in range(10) if k <= d % 10]
    return work(rows + [(999, "2010-04-02 09:00", [(0, 1), (30, 2)])])


def test_best_sellers_get_the_cheapest_places():
    w, p = month(), params()
    _, rack, _ = small_site(p)
    cost = 2 * rack.y / p["v"] + 2 * rack.lift
    day = w.days.index("2010-04-02")
    loc = storage.place(w, day, day + 1, rack, cost, p, "popular", 1)
    price = [cost[loc[k][0]] for k in range(10)]
    assert price == sorted(price) and price[0] == pytest.approx(cost.min())
    assert len(loc[30]) == 1                                             # sold for the first time this month: still gets a place
    used = [s for q in loc for s in q]
    assert len(used) == len(set(used))
    other = storage.place(w, day, day + 1, rack, cost, p, "random", 1)
    assert np.mean([cost[other[k][0]] for k in range(10)]) > np.mean(price)


def test_too_much_stock_is_an_error_and_the_site_then_keeps_less():
    w, p = month(), params(cover_days=4000)
    _, rack, _ = small_site(p)
    day = w.days.index("2010-04-02")
    with pytest.raises(storage.NoRoom):
        storage.place(w, day, day + 1, rack, np.zeros(rack.n), p, "random", 1)
    site = runs.Site(w, p)
    lay, _, _ = small_site(p)
    r = site.robot_day(lay, 1, day)
    assert r["lines_done"] == 2 and site.squeezed["2010-04"] < 4000


def test_robots_in_repair_stay_out_for_the_day():
    w = month()
    lay, _, _ = small_site(params())
    day = w.days.index("2010-04-02")
    assert [runs.Site(w, params(uptime=u)).robot_day(lay, 3, day)["robots_in"] for u in (1.0, 0.0)] == [3, 1]     # one robot is always kept
    assert runs.Site(w, params(uptime=0.0)).robot_day(lay, 3, day, outages=False)["robots_in"] == 3


def test_lift_seconds_in_the_site_are_there_and_back():
    w, p = month(), params()
    lay, own, _ = small_site(p)
    rack, _ = runs.Site(w, p)._robot_places(lay, "2010-04")
    assert rack.lift.tolist() == pytest.approx(own.lift.tolist())
