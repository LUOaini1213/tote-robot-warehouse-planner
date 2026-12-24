"""Small hand-made cases, so that every expected number can be worked out on paper."""
import numpy as np
import pandas as pd

from toteplan import demand, layout, storage
from toteplan.common import load_params


def params(**change):
    return {**load_params(), "t_cv": 0.0, **change}


def boxes(rows):
    """rows: [(seconds after opening, order, [(product, quantity), ...]), ...]"""
    ptr = np.r_[0, np.cumsum([len(r[2]) for r in rows])].tolist()
    return {"t": [float(r[0]) for r in rows], "ptr": ptr, "order": np.array([r[1] for r in rows]),
            "sku": [s for r in rows for s, _ in r[2]], "qty": [q for r in rows for _, q in r[2]]}


def small_site(p, aisles=3, stations=1, chargers=1, positions=200):
    """A three-aisle building with product s in slot s."""
    lay = layout.robot_layout(positions, aisles, stations, chargers, p)
    h = np.array(layout.level_heights(lay["levels"], p["level_pitch"]))
    rack = storage.Rack(lay, 2 * np.abs(h - (h[0] + h[-1]) / 2) / p["v_lift"])
    return lay, rack, [[s] for s in range(rack.n)]


def orders(rows):
    """rows: [(order, 'YYYY-MM-DD HH:MM', [(product, quantity), ...]), ...] -> (orders, lines, products)"""
    o = pd.DataFrame({"order": [r[0] for r in rows], "time": pd.to_datetime([r[1] for r in rows])})
    ln = pd.DataFrame([(r[0], s, q) for r in rows for s, q in r[2]], columns=["order", "sku", "qty"])
    return o, ln, int(ln.sku.max()) + 1


def work(rows, units_tote=60, first_day=None):
    return demand.build(*orders(rows), units_tote, first_day)
