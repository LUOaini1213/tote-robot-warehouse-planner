"""Which product sits in which place. Rebuilt at the start of every month from past sales only."""
from __future__ import annotations

import numpy as np

from . import layout as L
from .demand import Work, _range, stock_plan


class NoRoom(ValueError):
    pass


class Rack:
    """Tote positions of one building: aisle, depth into the aisle, and seconds of lifting per stop."""

    def __init__(self, lay: dict, height_cost: np.ndarray):
        A, B, V, P = lay["aisles"], lay["bays"], lay["levels"], lay["per_bay"]
        a, _, b, k, v = np.meshgrid(np.arange(A), np.arange(2), np.arange(B), np.arange(P), np.arange(V), indexing="ij")
        self.aisle = a.ravel()
        self.y = ((b * P + k + 0.5) * L.SLOT_W).ravel()
        self.level = v.ravel()
        self.lift = height_cost[self.level]
        self.n = len(self.aisle)


def place(w: Work, day: int, end: int, rack: Rack, cost: np.ndarray, p: dict, policy: str, seed: int) -> list[list[int]]:
    """Slots of every product for the month [day, end). ``policy``: 'popular' puts the products with the
    most recent order lines in the cheapest places; 'random' ignores sales. Products nobody planned for
    get one free place each."""
    rng = np.random.default_rng([seed, day])
    totes, lines = stock_plan(w, day, p["cover_days"], p["units_tote"])
    order = np.lexsort((rng.random(rack.n), np.round(cost, 3))) if policy == "popular" else rng.permutation(rack.n)
    sku = np.repeat(np.arange(w.n_sku), totes)
    weight = np.repeat(lines / np.maximum(1, totes), totes)
    if policy == "popular":
        sku = sku[np.lexsort((rng.random(len(sku)), -weight))]
    else:
        sku = rng.permutation(sku)
    seen = np.unique(w.line_sku[_range(w, day, end)])
    new = seen[totes[seen] == 0]
    if len(sku) + len(new) > rack.n:
        raise NoRoom(f"{len(sku) + len(new)} totes do not fit into {rack.n} positions")
    loc: list[list[int]] = [[] for _ in range(w.n_sku)]
    for s, slot in zip(sku.tolist(), order.tolist()):
        loc[s].append(slot)
    free = rng.permutation(order[len(sku):])
    for s, slot in zip(new.tolist(), free.tolist()):
        loc[s].append(slot)
    return loc
