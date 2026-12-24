"""Discrete-event simulation of one day in the tote-robot warehouse (SimPy).

What happens:
1. Boxes to be filled arrive at the real order times and queue. A station that has an open place takes
   the next box. Every product the box needs becomes one tote request at that station; if the same
   tote is already on its way there, the box just joins that request.
2. A robot takes the longest-waiting request of the least-supplied station, adds others from nearby
   aisles until it carries ``carry`` totes, visits the aisles, and at every stop takes a tote out and
   puts a returning tote into the place it has just emptied.
3. One robot per aisle at a time. If the next aisle is taken, the robot tries another one of its list first.
4. At the station the robot puts its totes on the buffer shelf, takes finished ones, and leaves. The
   picker works through the shelf in order of arrival.
5. Refill totes run when no picking request is waiting (or after two hours at the latest).
6. Robots charge whenever they have nothing to do, and must charge when 15% is left. An idle robot also
   clears finished totes off the buffer shelves.
The day ends when every box is done and every tote is back in the rack.
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np
import simpy

from .demand import CUTOFF_H, OPEN_H, CLOSE_H, Work

DOCKS = 2                  # robots that can stand at one station at a time
AHEAD = 24                 # size of the buffer shelf: most totes on the way to, or waiting at, one station
LOOK = 60                  # requests a robot looks through to fill its trip
REFILL_MAX_WAIT = 2 * 3600
LANE_GAP = 1.5             # from the driving line in the front lane to the mouth of an aisle
STATION_GAP = 2.0          # from the driving line to a station's buffer shelf
CLEAR = 3                  # an idle robot clears a shelf with this many finished totes, or an idle picker's shelf
LOW, HIGH = 0.15, 0.80     # must charge below LOW, may leave the charger at HIGH


class Request:
    __slots__ = ("sku", "lines", "born", "blocked")

    def __init__(self, sku, born):
        self.sku, self.lines, self.born, self.blocked = sku, [], born, False


class Station:
    __slots__ = ("x", "open", "pending", "waiting", "inbound", "ahead", "done", "claimed", "dock", "signal", "busy",
                 "refill", "peak")

    def __init__(self, env, x, refill=False):
        self.x, self.refill = x, refill
        self.open = 0                       # boxes being filled
        self.pending = {}                   # product -> Request not yet at the picker
        self.waiting = deque()              # requests no robot has taken
        self.inbound = deque()              # totes on the buffer shelf
        self.ahead = 0                      # totes on the way or on the shelf
        self.done = deque()                 # finished totes, to be taken away
        self.claimed = 0                    # finished totes an idle robot is already coming for
        self.dock = simpy.Resource(env, DOCKS)
        self.signal = None                  # the picker sleeps on this
        self.busy = 0.0
        self.peak = 0


class Day:
    """One simulated day. ``service(rng, base)`` may be replaced for checks against queueing formulas."""

    def __init__(self, boxes: dict, loc, rack, lay: dict, robots: int, p: dict, seed: int, refills=(),
                 trace: bool = False, service=None):
        self.env = env = simpy.Environment()
        self.p, self.lay, self.rack = p, lay, rack
        self.rng = np.random.default_rng(seed)
        self.boxes = boxes
        self.n_box = len(boxes["t"])
        self.left = np.diff(boxes["ptr"]).tolist()              # lines still to pick, per box
        self.finish = [0.0] * self.n_box
        self.base_loc, self.loc = loc, {}
        self.aisle_x = lay["aisle_x"]
        self.slot_aisle, self.slot_y, self.slot_lift = rack.aisle.tolist(), rack.y.tolist(), rack.lift.tolist()
        self.aisles = [simpy.Resource(env, 1) for _ in range(lay["aisles"])]
        self.stations = [Station(env, x) for x in lay["station_x"]]
        self.refills = [Station(env, x, refill=True) for x in lay["refill_x"]]
        self.all = [*self.stations, *self.refills]
        self.chargers = simpy.Resource(env, max(1, lay["chargers"]))
        self.queue = deque()
        self.sleeping: deque = deque()
        self.empty: list[int] = []                              # emptied slots, one per tote that is out
        self.boxes_left, self.refills_left, self.totes_out = self.n_box, len(refills), 0
        self.over = env.event()
        self.visits = self.refill_visits = self.lines_done = self.blocked = self.trips = self.stops = 0
        self.acct = [dict(move=0.0, handle=0.0, wait_aisle=0.0, wait_dock=0.0, charge=0.0, idle=0.0) for _ in range(robots)]
        self.asleep = [None] * robots                           # (since, charging, battery) of robots with nothing to do
        self.nap = [None] * robots                              # the event each of them sleeps on
        self.doing = [("idle", 0.0)] * robots                   # (kind, since) of the action a robot is in the middle of
        self.trace = [[] for _ in range(robots)] if trace else None
        self.log = [] if trace else None
        cv = p["t_cv"]
        self.service = service or ((lambda rng, base: base * rng.gamma(1 / cv**2, cv**2)) if cv > 0 else (lambda rng, base: base))
        env.process(self.arrivals())
        if len(refills):
            env.process(self.refill_plan(refills))
        for s in self.all:
            env.process(self.picker(s))
        for i in range(robots):
            env.process(self.robot(i, lay["front"] * (i + 0.5) / robots))

    # ---- small helpers -------------------------------------------------------------------------
    def move(self, d: float) -> float:
        """Seconds for a straight move of d metres, starting and ending at rest."""
        v, a = self.p["v"], self.p["acc"]
        return d / v + v / a if d >= v * v / a else 2 * math.sqrt(d / a)

    def places(self, sku: int) -> list[int]:
        got = self.loc.get(sku)
        if got is None:
            got = self.loc[sku] = list(self.base_loc[sku])
        return got

    def wake(self, n: int) -> None:
        while n > 0 and self.sleeping:
            self.sleeping.popleft().succeed()
            n -= 1

    def free_a_plug(self) -> None:
        """A robot must charge: an idle robot that only tops up has to leave its charger."""
        if self.chargers.count >= self.chargers.capacity:
            for i, state in enumerate(self.asleep):
                if state is not None and state[1] and self.nap[i] in self.sleeping:
                    self.sleeping.remove(self.nap[i])
                    self.nap[i].succeed()
                    return

    def check_over(self) -> None:
        if self.boxes_left == 0 and self.refills_left == 0 and self.totes_out == 0 and not self.over.triggered:
            self.over.succeed()

    # ---- work coming in ------------------------------------------------------------------------
    def arrivals(self):
        t, env = self.boxes["t"], self.env
        i = 0
        while i < self.n_box:
            if t[i] > env.now:
                yield env.timeout(t[i] - env.now)
            now = env.now
            while i < self.n_box and t[i] <= now:
                self.queue.append(i)
                i += 1
            self.hand_out()

    def refill_plan(self, refills):
        gap = 9 * 3600 / len(refills)
        for sku in refills:
            r = Request(sku, self.env.now)
            min(self.refills, key=lambda q: len(q.waiting) + q.ahead).waiting.append(r)
            self.wake(1)
            yield self.env.timeout(gap)

    def hand_out(self) -> None:
        """Give waiting boxes to stations with an open place."""
        slots, ptr, sku, qty = self.p["slots"], self.boxes["ptr"], self.boxes["sku"], self.boxes["qty"]
        new = 0
        while self.queue:
            s = min(self.stations, key=lambda q: (q.open, len(q.pending)))
            if s.open >= slots:
                break
            b = self.queue.popleft()
            s.open += 1
            for j in range(ptr[b], ptr[b + 1]):
                r = s.pending.get(sku[j])
                if r is None:
                    r = s.pending[sku[j]] = Request(sku[j], self.env.now)
                    s.waiting.append(r)
                    new += 1
                r.lines.append((b, qty[j]))
        if new:
            self.wake(1 + new // self.p["carry"])

    # ---- the person at the station -------------------------------------------------------------
    def picker(self, s: Station):
        env, p = self.env, self.p
        while True:
            if not s.inbound:
                s.signal = env.event()
                yield s.signal
            r = s.inbound.popleft()
            if s.refill:
                base = p["t_refill"]
            else:
                del s.pending[r.sku]
                base = p["t_tote"] + sum(p["t_line"] + p["t_unit"] * (q - 1) for _, q in r.lines)
            t = self.service(self.rng, base)
            s.busy += t
            yield env.timeout(t)
            s.ahead -= 1
            if s.refill:
                self.refills_left -= 1
            closed = 0
            for b, _ in r.lines:
                self.lines_done += 1
                self.left[b] -= 1
                if self.left[b] == 0:
                    self.finish[b] = env.now
                    self.boxes_left -= 1
                    s.open -= 1
                    closed += 1
                    if self.log is not None:
                        self.log.append(env.now)
            s.done.append(r.sku)
            if closed:
                self.hand_out()
            self.wake(1)

    # ---- robots --------------------------------------------------------------------------------
    def choose(self):
        """(station, [(request, slot)]) for the next trip, or None."""
        open_st = [s for s in self.stations if s.waiting and s.ahead < AHEAD]
        due = [s for s in self.refills if s.waiting and s.ahead < AHEAD]
        if due and (not open_st or any(self.env.now - s.waiting[0].born > REFILL_MAX_WAIT for s in due)):
            open_st = due
        for s in sorted(open_st, key=lambda q: (q.ahead, q.waiting[0].born)):
            room = min(self.p["carry"], AHEAD - s.ahead)
            seed, near = None, []
            for k, r in enumerate(s.waiting):
                if k >= LOOK:
                    break
                here = self.places(r.sku)
                if not here:
                    if not r.blocked:
                        r.blocked = True
                        self.blocked += 1
                    continue
                if seed is None:
                    slot = min(here, key=lambda q: abs(self.aisle_x[self.slot_aisle[q]] - s.x))
                    seed = (r, slot, self.slot_aisle[slot])
                else:
                    slot = min(here, key=lambda q: abs(self.slot_aisle[q] - seed[2]))
                    near.append((abs(self.slot_aisle[slot] - seed[2]), k, r, slot))
            if seed is None:
                continue
            near.sort()
            picks, used = [seed[:2]], {seed[0].sku}
            for _, _, r, slot in near:
                if len(picks) == room:
                    break
                if r.sku not in used:
                    picks.append((r, slot))
                    used.add(r.sku)
            for r, slot in picks:
                s.waiting.remove(r)
                self.places(r.sku).remove(slot)
            s.ahead += len(picks)
            self.totes_out += len(picks)
            return s, picks
        return None

    def robot(self, i: int, x: float):
        env, p, acct = self.env, self.p, self.acct[i]
        t_fork, carry = p["t_fork"], int(p["carry"])
        full = p["run_h"] * 3600
        rate = full / (p["charge_h"] * 3600)                    # working seconds gained per second of charging
        left, back, gap = full, [], STATION_GAP                 # battery, finished products on board, distance to the lane
        note = self.trace[i].append if self.trace is not None else None
        if note:
            note((0.0, x, 0.0, 0))
        while True:
            job = self.choose() if left > LOW * full else None
            if job is None and not back:
                if left <= LOW * full:                          # must charge; somebody else does what there is to do
                    self.wake(1)
                    self.free_a_plug()
                    with self.chargers.request() as plug:
                        yield from self.wait(i, "idle", plug)
                        yield from self.spend(i, "charge", (HIGH * full - left) / rate)
                        left = HIGH * full
                    continue
                s = max(self.all, key=lambda q: len(q.done) - q.claimed)
                ready = len(s.done) - s.claimed
                if ready >= CLEAR or (ready > 0 and not s.inbound):     # nothing to fetch: clear a shelf
                    claim = min(carry, ready)
                    s.claimed += claim
                    left -= yield from self.at_station(i, s, (), back, x, gap, note, claim)
                    x, gap = s.x, STATION_GAP
                    continue
                nap = self.nap[i] = env.event()
                self.sleeping.append(nap)
                plug = None
                if left < 0.98 * full and self.chargers.count < self.chargers.capacity and not self.chargers.queue:
                    plug = self.chargers.request()              # granted at once: a plug is free and nobody is waiting
                self.asleep[i] = (env.now, plug is not None, left)
                yield nap
                if plug is not None:
                    self.chargers.release(plug)
                left = self.wake_up(i, rate, full)
                continue

            s, picks = job if job else (None, [])
            stops: dict[int, list] = {}                         # aisle -> [(depth, seconds, slot, product to put back or -1)]
            aisle, y, lift = self.slot_aisle, self.slot_y, self.slot_lift
            for r, slot in picks:
                t = t_fork + lift[slot]
                if back:                                        # put one back into the place just emptied
                    stops.setdefault(aisle[slot], []).append((y[slot], 2 * t, slot, back.pop()))
                else:
                    self.empty.append(slot)
                    stops.setdefault(aisle[slot], []).append((y[slot], t, slot, -1))
            near = aisle[picks[0][1]] if picks else min(range(len(self.aisle_x)), key=lambda a: abs(self.aisle_x[a] - x))
            while back:                                         # more to put back than to take
                slot = min(self.empty, key=lambda q: abs(aisle[q] - near))
                self.empty.remove(slot)
                stops.setdefault(aisle[slot], []).append((y[slot], t_fork + lift[slot], slot, back.pop()))
            start, n_aisles = env.now, len(stops)
            while stops:
                a = min(stops, key=lambda q: (self.aisles[q].count, abs(self.aisle_x[q] - x)))
                yield from self.spend(i, "move", self.move(abs(self.aisle_x[a] - x) + gap))
                x, gap = self.aisle_x[a], 0.0
                if note:
                    note((env.now, x, 0.0, len(picks)))
                with self.aisles[a].request() as turn:
                    yield from self.wait(i, "wait_aisle", turn)
                    if note:
                        note((env.now, x, 0.0, len(picks)))
                    t0, at, todo = env.now, -LANE_GAP, sorted(stops.pop(a))
                    for yy, h, slot, sku in todo:
                        if yy != at:
                            yield from self.spend(i, "move", self.move(yy - at))
                            at = yy
                        if note:
                            note((env.now, x, yy, len(picks)))
                        yield from self.spend(i, "handle", h)
                        if sku >= 0:                            # from now on others can count on this tote
                            self.places(sku).append(slot)
                            self.totes_out -= 1
                        if note:
                            note((env.now, x, yy, len(picks)))
                    yield from self.spend(i, "move", self.move(at + LANE_GAP))
                    if note:
                        note((env.now, x, 0.0, len(picks)))
            left -= env.now - start
            self.check_over()
            if s is not None:
                self.trips += 1
                self.stops += n_aisles
                left -= yield from self.at_station(i, s, picks, back, x, gap, note)
                x, gap = s.x, STATION_GAP

    def spend(self, i: int, kind: str, seconds: float):
        """Robot i does something that takes a known time; book it when it is done."""
        self.doing[i] = (kind, self.env.now)
        yield self.env.timeout(seconds)
        self.acct[i][kind] += seconds

    def wait(self, i: int, kind: str, event):
        """Robot i waits for its turn."""
        since = self.env.now
        self.doing[i] = (kind, since)
        yield event
        self.acct[i][kind] += self.env.now - since

    def wake_up(self, i: int, rate: float, full: float) -> float:
        """Book the time a robot had nothing to do; part of it was charging if it had a plug. Returns the battery."""
        since, plugged, left = self.asleep[i]
        self.asleep[i] = None
        gone = self.env.now - since
        on = min(gone, (full - left) / rate) if plugged else 0.0
        self.acct[i]["charge"] += on
        self.acct[i]["idle"] += gone - on
        return left + on * rate

    def at_station(self, i: int, s: Station, picks, back: list, x: float, gap: float, note, claim: int = 0):
        """Drive to station s, put the picked totes on its shelf, take finished ones. Returns seconds used."""
        env, t_hand, carry = self.env, self.p["t_hand"], int(self.p["carry"])
        start = env.now
        if s.x != x or not gap:
            yield from self.spend(i, "move", self.move(abs(s.x - x) + gap + STATION_GAP))
        if note:
            note((env.now, s.x, -STATION_GAP, len(picks)))
        with s.dock.request() as place:
            yield from self.wait(i, "wait_dock", place)
            if picks:
                yield from self.spend(i, "handle", t_hand * len(picks))
                for r, _ in picks:
                    s.inbound.append(r)
                if s.refill:
                    self.refill_visits += len(picks)
                else:
                    self.visits += len(picks)
                s.peak = max(s.peak, len(s.inbound))
                if s.signal is not None and not s.signal.triggered:
                    s.signal.succeed()
            s.claimed -= claim
            take = min(carry, len(s.done))
            for _ in range(take):
                back.append(s.done.popleft())
            if take:
                yield from self.spend(i, "handle", t_hand * take)
        if note:
            note((env.now, s.x, -STATION_GAP, 0))
        return env.now - start

    def run(self) -> None:
        self.check_over()
        self.env.run(until=self.over)
        full = self.p["run_h"] * 3600
        for i, nap in enumerate(self.asleep):                   # book what each robot was in the middle of
            if nap is not None:
                self.wake_up(i, full / (self.p["charge_h"] * 3600), full)
            else:
                kind, since = self.doing[i]
                self.acct[i][kind] += self.env.now - since


def boxes_of_day(w: Work, d: int) -> dict:
    a, b = int(w.day_ptr[d]), int(w.day_ptr[d + 1])
    lo, hi = int(w.box_ptr[a]), int(w.box_ptr[b])
    return {"t": w.box_t[a:b].tolist(), "ptr": (w.box_ptr[a:b + 1] - lo).tolist(), "sku": w.line_sku[lo:hi].tolist(),
            "qty": w.line_qty[lo:hi].tolist(), "order": w.box_order[a:b]}


def refills_of_day(boxes: dict, units_tote: float, rng) -> list[int]:
    """One refill for every ``units_tote`` units that leave: products in proportion to today's units."""
    sku, qty = np.asarray(boxes["sku"]), np.asarray(boxes["qty"])
    if not len(sku):
        return []
    per = np.bincount(sku, weights=qty)
    edge = np.cumsum(per)
    marks = np.arange(units_tote / 2, edge[-1], units_tote)
    out = np.searchsorted(edge, marks)
    return rng.permutation(out).tolist()


def service_numbers(t: np.ndarray, n: np.ndarray, finish: np.ndarray, order: np.ndarray, close_h: float = CLOSE_H) -> dict:
    """Day-level service facts from box arrival, lines per box, finish time (all seconds after opening).
    A day is ok when everything that came in by the cut-off (16:00) is picked by ``close_h``."""
    cut, close = (CUTOFF_H - OPEN_H) * 3600, (close_h - OPEN_H) * 3600
    early = t <= cut
    ids, inv = np.unique(order, return_inverse=True)
    o_done = np.zeros(len(ids))
    np.maximum.at(o_done, inv, finish)
    o_start = np.full(len(ids), np.inf)
    np.minimum.at(o_start, inv, t)
    hour = np.minimum(t // 3600, CLOSE_H - OPEN_H - 1).astype(int)
    per_hour = np.bincount(hour, weights=n, minlength=CLOSE_H - OPEN_H)
    peak = int(np.argmax(per_hour))
    in_peak = hour == peak
    return {
        "lines": int(n.sum()),
        "ok": bool(finish[early].max(initial=0.0) <= close),
        "early_done_h": float(OPEN_H + finish[early].max(initial=0.0) / 3600),
        "all_done_h": float(OPEN_H + finish.max(initial=0.0) / 3600),
        "late_lines": int(n[early & (finish > close)].sum()),
        "peak_hour": OPEN_H + peak, "peak_lines": int(per_hour[peak]),
        "peak_clear_min": float((finish[in_peak].max(initial=0.0) - (peak + 1) * 3600) / 60),
        "order_min": ((o_done - o_start) / 60).tolist(),
    }


def summarise(day: Day, boxes: dict, close_h: float = CLOSE_H) -> dict:
    n = np.diff(boxes["ptr"])
    out = service_numbers(np.asarray(boxes["t"]), n, np.asarray(day.finish), boxes["order"], close_h)
    total = {k: sum(a[k] for a in day.acct) for k in day.acct[0]} if day.acct else {}
    out.update({
        "visits": day.visits, "refill_visits": day.refill_visits, "trips": day.trips, "aisles_per_trip": day.stops / max(1, day.trips),
        "lines_done": day.lines_done, "blocked": day.blocked,
        "end": day.env.now, "robot_seconds": total, "clock_gap": max((abs(sum(a.values()) - day.env.now) for a in day.acct), default=0.0),
        "picker_busy": [s.busy for s in day.stations],
        "refill_busy": sum(s.busy for s in day.refills), "shelf_peak": max(s.peak for s in day.stations),
    })
    return out
