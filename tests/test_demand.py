import numpy as np
import pytest
from helpers import orders, work

from toteplan import demand


def test_boxes_never_hold_more_than_a_tote():
    order = np.array([1, 1, 1, 1, 2, 2])
    qty = np.array([30, 20, 20, 40, 10, 50])
    assert demand.split_boxes(order, qty, 60).tolist() == [0, 0, 1, 1, 2, 2]


def test_evening_orders_wait_for_the_next_trading_day_and_big_lines_are_left_out():
    w = work([(0, "2010-03-01 07:30", [(0, 1)]), (1, "2010-03-01 09:00", [(0, 2), (1, 60)]), (2, "2010-03-01 18:00", [(1, 3)]),
              (3, "2010-03-03 10:00", [(2, 4)]), (4, "2010-03-03 19:00", [(2, 5)])])
    assert w.days == ["2010-03-01", "2010-03-03"]
    assert w.box_day.tolist() == [0, 0, 1, 1] and w.box_t.tolist() == [0, 3600, 0, 7200]
    assert w.line_qty.tolist() == [1, 2, 3, 4]                       # 60 units go to the bulk area
    assert w.counts["bulk_lines"] == 1 and w.counts["orders_after_last_day"] == 1


def test_needed_pace_by_hand():
    # 100 lines at 08:00 and 80 at 14:00, all before the cut-off; 40 at 17:00 do not count
    w = work([(i, "2010-03-01 08:00", [(i, 1)]) for i in range(100)] + [(100 + i, "2010-03-01 14:00", [(i, 1)]) for i in range(80)]
             + [(200 + i, "2010-03-01 17:00", [(i, 1)]) for i in range(40)])
    # from 08:00: 180 lines in 10 h; from 14:00: 80 lines in 4 h
    assert demand.needed_pace(w, 18, 0).tolist() == [pytest.approx(20.0)]
    assert demand.needed_pace(w, 18, 1).tolist() == [pytest.approx(80 / 3)]
    # as used: the last box gets 20 minutes, so the 80 lines of 14:00 have to be out by 17:40
    assert demand.needed_pace(w).tolist() == [pytest.approx(80 / (3 + 40 / 60))]


def _month_orders(qty_later):
    rows = [(d, f"2010-03-{d + 1:02d} 09:00", [(0, 30), (1, 1)]) for d in range(20)]
    return rows + [(50, "2010-04-05 09:00", [(0, qty_later), (2, 5)]), (51, "2010-04-06 09:00", [(0, qty_later)])]


def test_stock_plan_uses_only_the_past():
    a, b = work(_month_orders(1)), work(_month_orders(59))
    day = demand.month_starts(a)["2010-04"]
    for w in (a, b):
        totes, lines = demand.stock_plan(w, day, 10, 60)
        assert totes.tolist() == [5, 1, 0]                           # 30 a day x 10 days / 60; at least one; not sold yet
        assert lines.tolist() == [20, 20, 0]
    need = {r["month"]: r for r in demand.storage_need(a, 10, 60)}
    assert need["2010-04"]["totes"] == 7 and need["2010-04"]["new_products"] == 1


def test_second_year_starts_where_the_first_ends():
    o, ln, n = orders([(0, "2010-11-30 12:00", [(0, 1)]), (1, "2010-12-01 12:00", [(1, 1)])])
    w = demand.build(o, ln, n, 60, first_day="2010-12-01")
    assert w.first == 1 and list(w.sim_days()) == [1]
