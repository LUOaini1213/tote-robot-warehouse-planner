import numpy as np
import pytest
from helpers import boxes, params

from toteplan import layout, manual, selfcheck, storage


def shelves(p, aisles=4):
    return layout.manual_layout(400, aisles, p)


def test_walking_distance_by_hand():
    p = params()
    lay = shelves(p)                                   # 4 aisles of 5 m, 2.7 m apart, start in the middle of the front
    full = lay["rack_length"] + 2.5
    two = manual.tour_metres(np.array([0, 1]), np.array([1.0, 2.0]), lay)
    assert two == pytest.approx(2 * full + (5.4 - 1.35) + 2.7 + (5.4 - 4.05))
    one = manual.tour_metres(np.array([1, 1]), np.array([1.0, 3.0]), lay)
    assert one == pytest.approx(2 * (3.0 + 1.25) + 2 * (5.4 - 4.05))


def test_one_tour_by_hand():
    p = params()
    lay = shelves(p)
    where = (np.array([1, 2]), np.array([1.0, 1.0]))
    b = boxes([(0, 1, [(0, 1)]), (0, 1, [(1, 3)])])
    d = manual.ManualDay(b, where, lay, 1, p, 1)
    r = d.run()
    metres = manual.tour_metres(np.array([1, 2]), np.array([1.0, 1.0]), lay)
    # two boxes do not fill a cart of eight: wait 30 minutes, then go
    assert d.finish == [pytest.approx(1800 + 180 + metres / 0.8 + 2 * 15 + 0.5 * 2)] * 2
    assert r["tours"] == 1 and r["busy_h"] * 3600 == pytest.approx(d.finish[0] - 1800)


def test_full_cart_leaves_at_once_and_nobody_waits_after_four():
    p = params()
    lay = shelves(p)
    where = (np.zeros(1, int), np.ones(1))
    d = manual.ManualDay(boxes([(0, i, [(0, 1)]) for i in range(8)]), where, lay, 1, p, 1)
    d.run()
    assert d.finish[0] < 1800
    d = manual.ManualDay(boxes([(8 * 3600 + 60, 1, [(0, 1)])]), where, lay, 1, p, 1)
    d.run()
    assert d.finish[0] < 8 * 3600 + 60 + 600


def test_borrowed_products_get_one_of_the_free_shelves():
    where, free = (np.array([2, -1, 0, -1]), np.array([1.0, 0.0, 2.0, 0.0])), (np.array([3, 3, 1]), np.array([4.0, 5.0, 6.0]))
    a, y = manual.add_places(where, free, [0, 1, 3, 1], np.random.default_rng(1))
    assert a[[0, 2]].tolist() == [2, 0] and y[[0, 2]].tolist() == [1.0, 2.0] and where[0][1] == -1
    got = {(int(a[k]), float(y[k])) for k in (1, 3)}
    assert len(got) == 2 and got <= {(3, 4.0), (3, 5.0), (1, 6.0)}
    with pytest.raises(storage.NoRoom):
        manual.add_places(where, (free[0][:1], free[1][:1]), [1, 3], np.random.default_rng(1))


def test_people_wait_matches_erlang():
    r = selfcheck.people_wait(params(), 3, 0.7, 60_000)
    assert abs(r["difference"]) < 0.08
