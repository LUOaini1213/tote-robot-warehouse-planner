"""Orders -> work for the picking area: which lines, which boxes, on which day, at what time.

Rules (the same for the robot warehouse and the manual one):
* The picking area is open from 08:00. An order that comes in after 18:00 waits for the next
  trading day and is there when the doors open.
* A line of ``units_tote`` (60) units or more is a full-tote line. It goes to the bulk area and is
  not part of either warehouse here.
* An order is packed into boxes of at most 60 units, filled in product order.
* Products that sold in the last 60 trading days have a place in the picking area. Each gets enough
  totes for ``cover_days`` of its recent sales, at least one. Places are refreshed every month, and
  only sales before that month are used.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .common import ORDERS, SPLIT_DAY

OPEN_H, CLOSE_H, CUTOFF_H = 8, 18, 16
HISTORY_DAYS, RECENT_DAYS = 60, 20


@dataclass
class Work:
    """Everything the simulations need, as flat arrays."""
    days: list                      # trading days, 'YYYY-MM-DD'
    n_sku: int
    box_day: np.ndarray             # index into days
    box_t: np.ndarray               # seconds after opening
    box_order: np.ndarray
    box_ptr: np.ndarray             # lines of box b are [ptr[b], ptr[b+1])
    line_sku: np.ndarray
    line_qty: np.ndarray
    day_ptr: np.ndarray             # boxes of day d are [day_ptr[d], day_ptr[d+1])
    first: int = 0                  # days before this one are history only
    counts: dict = field(default_factory=dict)

    def sim_days(self) -> range:
        return range(self.first, len(self.days))

    def day_lines(self) -> np.ndarray:
        n = np.diff(self.box_ptr)
        return np.bincount(self.box_day, weights=n, minlength=len(self.days)).astype(int)

    def day_units(self) -> np.ndarray:
        day = np.repeat(self.box_day, np.diff(self.box_ptr))
        return np.bincount(day, weights=self.line_qty, minlength=len(self.days)).astype(int)


def read_orders(part: str) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """part = 'design' (first year), 'check' (second year, with the end of the first as history)."""
    o = pd.read_csv(ORDERS / "orders.csv.gz", parse_dates=["time"], usecols=["order", "time"])
    ln = pd.read_csv(ORDERS / "lines.csv.gz")
    n_sku = int(ln.sku.max()) + 1
    split = pd.Timestamp(SPLIT_DAY)
    keep = o.time < split if part == "design" else o.time >= split - pd.Timedelta(days=110)
    o = o[keep]
    return o, ln[ln.order.isin(o.order)], n_sku


def split_boxes(order: np.ndarray, qty: np.ndarray, limit: int) -> np.ndarray:
    """Box number of every line. Lines are in order sequence; a box never holds more than ``limit``."""
    out = np.empty(len(order), dtype=np.int64)
    box, room, last = -1, 0, None
    for i, (o, q) in enumerate(zip(order.tolist(), qty.tolist())):
        if o != last or q > room:
            box, room, last = box + 1, limit, o
        out[i] = box
        room -= q
    return out


def prepare(part: str, units_tote: int = 60) -> Work:
    o, ln, n_sku = read_orders(part)
    return build(o, ln, n_sku, units_tote, first_day=SPLIT_DAY if part == "check" else None)


def build(o: pd.DataFrame, ln: pd.DataFrame, n_sku: int, units_tote: int = 60, first_day: str | None = None) -> Work:
    """o: order, time.  ln: order, sku, qty."""
    day = o.time.dt.normalize()
    sec = (o.time - day).dt.total_seconds() - OPEN_H * 3600
    trading = np.array(sorted(day.unique()))
    k = np.searchsorted(trading, day.to_numpy())
    late = (sec >= (CLOSE_H - OPEN_H) * 3600).to_numpy()
    k = k + late                                        # the next trading day
    t = np.where(late, 0.0, np.maximum(0.0, sec.to_numpy()))
    lost = k >= len(trading)                            # evening orders of the very last day
    info = pd.DataFrame({"order": o.order.to_numpy(), "k": k, "t": t})[~lost]

    ln = ln.merge(info, on="order")
    bulk = ln.qty >= units_tote
    each = ln[~bulk].sort_values(["k", "t", "order", "sku"], kind="stable")
    box = split_boxes(each.order.to_numpy(), each.qty.to_numpy(), units_tote)
    first_line = np.flatnonzero(np.r_[True, np.diff(box) > 0])
    box_day = each.k.to_numpy()[first_line]
    days = [str(d)[:10] for d in trading]
    w = Work(
        days=days, n_sku=n_sku, box_day=box_day, box_t=each.t.to_numpy()[first_line],
        box_order=each.order.to_numpy()[first_line], box_ptr=np.r_[first_line, len(each)],
        line_sku=each.sku.to_numpy(), line_qty=each.qty.to_numpy(),
        day_ptr=np.searchsorted(box_day, np.arange(len(days) + 1)),
        first=days.index(next(d for d in days if d >= first_day)) if first_day else 0,
        counts={"orders": int(len(info)), "orders_after_last_day": int(lost.sum()), "lines": int(len(ln)),
                "bulk_lines": int(bulk.sum()), "units": int(ln.qty.sum()), "bulk_units": int(ln.qty[bulk].sum())})
    return w


def month_starts(w: Work) -> dict[str, int]:
    """{'YYYY-MM': index of the first simulated trading day of that month}."""
    out: dict[str, int] = {}
    for d in w.sim_days():
        out.setdefault(w.days[d][:7], d)
    return out


def _range(w: Work, a: int, b: int) -> slice:
    return slice(w.box_ptr[w.day_ptr[a]], w.box_ptr[w.day_ptr[b]])


def stock_plan(w: Work, day: int, cover_days: float, units_tote: float) -> tuple[np.ndarray, np.ndarray]:
    """(totes per product, recent order lines per product) for the month that starts on ``day``."""
    past = _range(w, max(0, day - HISTORY_DAYS), day)
    lines = np.bincount(w.line_sku[past], minlength=w.n_sku)
    a = max(0, day - RECENT_DAYS)
    recent = _range(w, a, day)
    units = np.bincount(w.line_sku[recent], weights=w.line_qty[recent], minlength=w.n_sku)
    daily = units / max(1, day - a)
    totes = np.where(lines > 0, np.maximum(1, np.ceil(daily * cover_days / units_tote - 1e-9)), 0).astype(int)
    return totes, lines


def storage_need(w: Work, cover_days: float, units_tote: float) -> list[dict]:
    """Totes needed month by month: planned stock plus one for each product that turns up unplanned."""
    starts = month_starts(w)
    keys = list(starts)
    out = []
    for i, m in enumerate(keys):
        a, b = starts[m], starts[keys[i + 1]] if i + 1 < len(keys) else len(w.days)
        totes, _ = stock_plan(w, a, cover_days, units_tote)
        seen = np.unique(w.line_sku[_range(w, a, b)])
        new = int((totes[seen] == 0).sum())
        out.append({"month": m, "products": int((totes > 0).sum()) + new, "new_products": new,
                    "totes": int(totes.sum()) + new, "full_history": a - w.first >= HISTORY_DAYS or w.first > 0})
    return out


LEAD_H = 1 / 3          # the last box still needs about 20 minutes from request to finished


def needed_pace(w: Work, close_h: float = CLOSE_H, lead_h: float = LEAD_H) -> np.ndarray:
    """Lines per hour each day would need, at a constant pace, to finish all orders that came in by the
    cut-off before ``close_h``: the largest value of (lines still to come before the cut-off) / (time left)."""
    n = np.diff(w.box_ptr)
    out = []
    for d in w.sim_days():
        a, b = w.day_ptr[d], w.day_ptr[d + 1]
        t = w.box_t[a:b] / 3600
        early = t <= CUTOFF_H - OPEN_H
        rest = np.cumsum(n[a:b][early][::-1])[::-1]
        out.append(float((rest / (close_h - OPEN_H - lead_h - t[early])).max()) if early.any() else 0.0)
    return np.array(out)


def pct(x, q) -> float:
    return float(np.percentile(np.asarray(x, dtype=float), q))


def describe(w: Work, units_tote: float) -> dict:
    """Demand facts that the sizing uses."""
    lo = w.first
    lines, units = w.day_lines()[lo:], w.day_units()[lo:]
    boxes = np.bincount(w.box_day, minlength=len(w.days))[lo:]
    n = np.diff(w.box_ptr)
    sim = w.box_day >= lo
    order_id, inv = np.unique(w.box_order[sim], return_inverse=True)
    per_order = np.bincount(inv, weights=n[sim])
    order_day = np.zeros(len(order_id), int)
    order_day[inv] = w.box_day[sim]
    orders = np.bincount(order_day, minlength=len(w.days))[lo:]
    in_hours = sim & (w.box_t > 0)
    hour = (w.box_t // 3600).astype(int)
    H = CLOSE_H - OPEN_H
    grid = np.zeros((len(w.days), H))
    np.add.at(grid, (w.box_day[in_hours], hour[in_hours]), n[in_hours])
    grid = grid[lo:]
    flat = grid.ravel()
    sl = slice(w.box_ptr[w.day_ptr[lo]], None)
    by_sku = np.sort(np.bincount(w.line_sku[sl], minlength=w.n_sku))[::-1]
    sold = by_sku[by_sku > 0]
    share = np.cumsum(sold) / sold.sum()
    day_of_max = int(np.argmax(lines))
    r = lambda a: {"mean": float(np.mean(a)), "median": pct(a, 50), "p95": pct(a, 95), "max": float(np.max(a))}  # noqa: E731
    return {
        "from": w.days[lo], "to": w.days[-1], "trading_days": len(w.days) - lo,
        "orders": int(len(order_id)), "lines": int(lines.sum()), "units": int(units.sum()),
        "bulk_line_share": w.counts["bulk_lines"] / w.counts["lines"],
        "bulk_unit_share": w.counts["bulk_units"] / w.counts["units"],
        "orders_per_day": r(orders), "lines_per_day": r(lines), "units_per_day": r(units), "boxes_per_day": r(boxes),
        "lines_per_order": r(per_order), "lines_per_box": float(n[sim].mean()), "units_per_line": float(units.sum() / lines.sum()),
        "lines_per_hour": r(flat), "daily_peak_hour": r(grid.max(axis=1)),
        "busiest_day": w.days[lo + day_of_max],
        "p95_day_over_mean": pct(lines, 95) / float(lines.mean()),
        "p95_day_spread_over_hours": pct(lines, 95) / H,
        "needed_pace": r(needed_pace(w)),
        "needed_pace_two_shifts": r(needed_pace(w, close_h=24)),
        "lines_by_hour_share": [float(x) for x in grid.sum(axis=0) / lines.sum()],
        "share_waiting_at_opening": float(n[sim & (w.box_t <= 0)].sum() / lines.sum()),
        "products_sold": int(len(sold)),
        "top_share": {str(p): float(share[max(0, math.ceil(len(sold) * p / 100) - 1)]) for p in (1, 5, 10, 20, 50)},
        "refill_totes_per_day": r(units / units_tote),
        "daily_lines": [int(x) for x in lines],
    }
