"""The manual warehouse used for comparison: people walk with a cart and fill several boxes per tour.

Same orders, same boxes, same stock, same service rule as the robot warehouse. A tour starts when a
full cart of boxes is waiting, or when the oldest box has waited ``batch_wait_min`` minutes, or after
16:00 when nothing should wait any more. Walking follows the usual S-shape: walk through every aisle that has a
pick, alternate directions, turn back in the last one if the number of aisles is odd.
"""
from __future__ import annotations

from collections import deque

import numpy as np
import simpy

from . import layout as L
from .demand import CUTOFF_H, OPEN_H
from .simulate import service_numbers


def place_products(w, day: int, end: int, lay: dict, p: dict, policy: str, seed: int):
    """((aisle, depth) of the picking place of every product, (aisle, depth) of the places nobody uses).
    'popular': best sellers fill the aisles next to the start point; 'random': anywhere."""
    from .storage import place

    class Shelves:                                              # the same interface as storage.Rack
        A, B, V, P = lay["aisles"], lay["bays"], lay["levels"], lay["per_bay"]
        a, _, b, k, _v = np.meshgrid(np.arange(A), np.arange(2), np.arange(B), np.arange(P), np.arange(V), indexing="ij")
        aisle = a.ravel()
        y = ((b * P + k + 0.5) * L.SLOT_W).ravel()
        n = len(aisle)

    mid = lay["rack_width"] / 2
    cost = np.abs(np.asarray(lay["aisle_x"])[Shelves.aisle] - mid)
    loc = place(w, day, end, Shelves, cost, p, policy, seed)
    first = np.array([q[0] if q else -1 for q in loc])
    free = np.setdiff1d(np.arange(Shelves.n), [s for q in loc for s in q])
    return (np.where(first >= 0, Shelves.aisle[first], -1), np.where(first >= 0, Shelves.y[first], 0.0)), (Shelves.aisle[free], Shelves.y[free])


def add_places(where, free, needed: list[int], rng):
    """Orders borrowed from another month may ask for products without a shelf: give each one of the free places."""
    from .storage import NoRoom
    aisle, y = where
    needed = np.unique(needed)
    missing = needed[aisle[needed] < 0]
    if len(missing) > len(free[0]):
        raise NoRoom("no free shelf for borrowed products")
    pick = rng.permutation(len(free[0]))[:len(missing)]
    aisle, y = aisle.copy(), y.copy()
    aisle[missing], y[missing] = free[0][pick], free[1][pick]
    return aisle, y


def tour_metres(aisle: np.ndarray, y: np.ndarray, lay: dict) -> float:
    """S-shape walking distance from the start point (front, middle) and back."""
    seen = np.unique(aisle)
    x = np.asarray(lay["aisle_x"])[seen]
    mid, length = lay["rack_width"] / 2, lay["rack_length"] + L.MANUAL_LANE
    far = y[aisle == seen[-1]].max()
    odd = len(seen) % 2 == 1
    inside = (len(seen) - 1) * length + 2 * (far + L.MANUAL_LANE / 2) if odd else len(seen) * length
    return float(inside + abs(x[0] - mid) + (x[-1] - x[0]) + abs(x[-1] - mid))


class ManualDay:
    def __init__(self, boxes: dict, where, lay: dict, pickers: int, p: dict, seed: int, service=None):
        self.env = env = simpy.Environment()
        self.p, self.lay, self.boxes = p, lay, boxes
        self.aisle, self.y = where
        self.rng = np.random.default_rng(seed)
        self.n = len(boxes["t"])
        self.finish = [0.0] * self.n
        self.queue: deque = deque()
        self.busy = self.metres = 0.0
        self.tours = self.lines = 0
        self.sku, self.qty = np.asarray(boxes["sku"]), np.asarray(boxes["qty"])
        self.sleeping: deque = deque()
        self.over = env.event()
        self.open = self.n
        self.service = service or self.tour
        env.process(self.arrivals())
        for _ in range(pickers):
            env.process(self.picker())

    def arrivals(self):
        t, i, env = self.boxes["t"], 0, self.env
        while i < self.n:
            if t[i] > env.now:
                yield env.timeout(t[i] - env.now)
            while i < self.n and t[i] <= env.now:
                self.queue.append(i)
                i += 1
            self.wake()

    def wake(self):
        while self.sleeping:
            self.sleeping.popleft().succeed()

    def tour(self, rng, boxes: list[int]) -> float:
        p, ptr = self.p, self.boxes["ptr"]
        idx = np.concatenate([np.arange(ptr[b], ptr[b + 1]) for b in boxes])
        sku = self.sku[idx]
        metres = tour_metres(self.aisle[sku], self.y[sku], self.lay)
        pick = len(idx) * p["t_line_manual"] + p["t_unit"] * float((self.qty[idx] - 1).sum())
        if p["t_cv"] > 0:
            pick *= rng.gamma(len(idx) / p["t_cv"] ** 2, p["t_cv"] ** 2 / len(idx))
        self.metres += metres
        self.lines += len(idx)
        return p["t_setup"] + metres / p["walk"] + pick

    def picker(self):
        env, p, t = self.env, self.p, self.boxes["t"]
        cart, wait = int(p["cart_boxes"]), p["batch_wait_min"] * 60
        late = (CUTOFF_H - OPEN_H) * 3600
        while True:
            if not self.queue:
                nap = env.event()
                self.sleeping.append(nap)
                yield nap
                continue
            go_at = env.now if len(self.queue) >= cart else min(max(t[self.queue[0]] + wait, env.now), max(late, env.now))
            if go_at > env.now:                                 # wait for a fuller cart, but look again on every arrival
                nap = env.event()
                self.sleeping.append(nap)
                yield nap | env.timeout(go_at - env.now)
                if nap in self.sleeping:
                    self.sleeping.remove(nap)
                continue
            boxes = [self.queue.popleft() for _ in range(min(cart, len(self.queue)))]
            dt = self.service(self.rng, boxes)
            self.busy += dt
            self.tours += 1
            yield env.timeout(dt)
            for b in boxes:
                self.finish[b] = env.now
            self.open -= len(boxes)
            if self.open == 0:
                self.over.succeed()

    def run(self) -> dict:
        if self.n:
            self.env.run(until=self.over)
        n = np.diff(self.boxes["ptr"])
        out = service_numbers(np.asarray(self.boxes["t"]), n, np.asarray(self.finish), self.boxes["order"])
        out.update({"busy_h": self.busy / 3600, "metres": self.metres, "tours": self.tours, "end": self.env.now})
        return out
