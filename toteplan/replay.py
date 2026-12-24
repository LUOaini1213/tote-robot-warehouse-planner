"""One hour of the simulation as data for the page: where every robot is, what it does, how much is done."""
from __future__ import annotations

import numpy as np

from . import layout as L
from .demand import OPEN_H
from .simulate import Day, boxes_of_day, refills_of_day

LANE_Y, DOCK_Y = -1.1, -3.05       # where the picture puts a robot that is in front of an aisle, or at a station
STATE = {"idle": 0, "move": 1, "handle": 2, "wait_aisle": 3, "wait_dock": 3, "charge": 4}


class Filmed(Day):
    """The same day, but every action is written down as (robot, state, from, to)."""

    def __init__(self, *a, **kw):
        self.film: list[tuple] = []
        super().__init__(*a, trace=True, **kw)

    def spend(self, i, kind, seconds):
        path = self.trace[i]
        if kind == "move" and path[-1][0] < self.env.now:       # it stood still until now
            path.append((self.env.now, *path[-1][1:]))
        self.film.append((i, STATE[kind], self.env.now, self.env.now + seconds))
        yield from super().spend(i, kind, seconds)

    def wait(self, i, kind, event):
        since = self.env.now
        yield from super().wait(i, kind, event)
        if self.env.now > since:
            self.film.append((i, STATE[kind], since, self.env.now))

    def wake_up(self, i, rate, full):
        since, plugged, _ = self.asleep[i]
        self.film.append((i, STATE["charge" if plugged else "idle"], since, self.env.now))
        return super().wake_up(i, rate, full)


def film_hour(site, spec: dict, d: int, hour: int, every: int = 20) -> dict:
    """Simulate day d with the given plan and cut out [hour, hour + 1)."""
    p = site.p
    lay = L.robot_layout(spec["positions"], spec["aisles"], spec["stations"], spec["chargers"], p)
    rack, loc = site._robot_places(lay, site.w.days[d][:7])
    boxes = boxes_of_day(site.w, d)
    todo = refills_of_day(boxes, p["units_tote"], np.random.default_rng([site.seed, d]))
    day = Filmed(boxes, loc, rack, lay, spec["robots"], p, [site.seed, d, 11], todo)
    counts = []

    def watch(env):
        while True:
            counts.append((env.now, day.lines_done, len(day.queue), [len(s.inbound) for s in day.stations]))
            yield env.timeout(every)
    day.env.process(watch(day.env))
    day.run()
    a, b = (hour - OPEN_H) * 3600, (hour - OPEN_H + 1) * 3600
    robots = []
    for i, path in enumerate(day.trace):
        t = np.array([q[0] for q in path])
        lo = max(0, int(np.searchsorted(t, a, side="right")) - 1)
        hi = min(len(path), int(np.searchsorted(t, b, side="left")) + 1)
        keys, last = [], None
        for q in path[lo:hi]:
            key = [round(q[0] - a), round(q[1], 1), LANE_Y if q[2] == 0 else DOCK_Y if q[2] < 0 else round(q[2], 1)]
            if last is None or key != last:
                keys.append(key)
            last = key
        film = sorted((f for f in day.film if f[0] == i and f[3] > a and f[2] < b), key=lambda f: f[2])
        states, last = [], None
        for _, s, t0, _t1 in film:
            if s != last:
                states.append([max(0, round(t0 - a)), s])
            last = s
        robots.append({"path": keys, "state": states})
    n = np.diff(boxes["ptr"])
    arrived = np.array(boxes["t"])
    before = int(n[arrived < a].sum())
    series = [[round(t - a), done, waiting, shelf] for t, done, waiting, shelf in counts if a <= t <= b]
    came = [[round(t - a), int(n[arrived <= t].sum())] for t, *_ in counts if a <= t <= b]
    return {"day": site.w.days[d], "hour": hour, "robots": robots, "series": series, "came": came,
            "lines_before": before, "lines_in_hour": int(n[(arrived >= a) & (arrived < b)].sum()),
            "done_in_hour": series[-1][1] - series[0][1],
            "layout": {k: lay[k] for k in ("aisles", "bays", "aisle_pitch", "aisle_x", "rack_width", "rack_length", "refill_x", "station_x",
                                          "charger_x", "front", "hall_w", "hall_d")}}
