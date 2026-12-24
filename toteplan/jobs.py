"""Run simulation jobs, two at a time, and keep finished ones in _tmp/ so that a broken run can go on.

A job is a plain dict, so it can be sent to another process and used as a cache key. The key also holds
a hash of the simulation code and the parameters: change either and everything is simulated again.
"""
from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor

from . import layout as L
from .common import ROOT, _clean, load_params
from .demand import CLOSE_H, prepare

CACHE = ROOT / "_tmp" / "cache"
CODE = ("common", "demand", "layout", "storage", "simulate", "manual", "runs", "jobs")
KEEP = ("day", "lines", "ok", "early_done_h", "all_done_h", "peak_hour", "peak_lines", "peak_clear_min", "robots_in", "busy_h", "tours",
        "metres")
_work: dict = {}
_site: dict = {}


def code_hash() -> str:
    h = hashlib.sha256((ROOT / "config" / "params.json").read_bytes())
    for name in CODE:
        h.update((ROOT / "toteplan" / f"{name}.py").read_bytes())
    return h.hexdigest()[:16]


def site_for(job: dict):
    from .runs import Site

    p = {**load_params(), **job.get("params", {})}
    part = job.get("part", "design")
    if part not in _work:
        _work[part] = prepare(part)
    key = json.dumps([part, job.get("seed", 1), job.get("stock", 1.0), job.get("params", {})], sort_keys=True)
    if key not in _site:
        _site.clear()                               # one site at a time keeps memory small
        _site[key] = Site(_work[part], p, seed=job.get("seed", 1), stock_factor=job.get("stock", 1.0))
    return _site[key], p


def run_job(job: dict) -> dict:
    """job: kind 'robot' or 'manual'; positions, aisles, stations, refills, chargers, robots | pickers, policy;
    busiest (None = every day), grow, close_h, part, seed, stock, params."""
    from .runs import report

    site, p = site_for(job)
    days = site.busiest(job.get("busiest"))
    n = len(site.w.sim_days())
    if job["kind"] == "robot":
        lay = L.robot_layout(job["positions"], job["aisles"], job["stations"], job["chargers"], p, job.get("refills", 1))
        rows = site.robot_days(lay, job["robots"], days, grow=job.get("grow", 1.0), close_h=job.get("close_h", CLOSE_H))
    else:
        from .planner import manual_shape
        lay = manual_shape(job["positions"], p)
        rows = site.manual_days(lay, job["pickers"], days, policy=job.get("policy"), grow=job.get("grow", 1.0))
    out = report(rows, n)
    if job["kind"] == "manual":
        lines = sum(r["lines"] for r in rows)
        busy = sum(r["busy_h"] for r in rows)
        out.update({"lines_per_hour": lines / busy, "busy_h_per_day": busy / len(rows), "metres_per_line": sum(r["metres"] for r in rows) / lines,
                    "lines_per_tour": lines / sum(r["tours"] for r in rows)})
    out["stock_days_squeezed"] = dict(site.squeezed)
    out["rows"] = [{k: r[k] for k in KEEP if k in r} for r in rows]
    return _clean(out)


def _key(job: dict, code: str) -> str:
    return hashlib.sha256((code + json.dumps(job, sort_keys=True)).encode()).hexdigest()[:24]


def run_jobs(jobs: list[dict], workers: int | None = None, log=print) -> list[dict]:
    workers = workers or int(os.environ.get("TOTEPLAN_WORKERS", "2"))
    CACHE.mkdir(parents=True, exist_ok=True)
    code = code_hash()
    files = [CACHE / f"{_key(j, code)}.json" for j in jobs]
    todo = [i for i, f in enumerate(files) if not f.exists()]
    if todo:
        if workers > 1 and len(todo) > 1:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futures = {i: pool.submit(run_job, jobs[i]) for i in todo}
                for i, f in futures.items():
                    files[i].write_text(json.dumps(f.result()), encoding="utf-8")
                    log("   ", describe(jobs[i]), "->", f"{f.result()['pass_rate']:.1%}")
        else:
            for i in todo:
                r = run_job(jobs[i])
                files[i].write_text(json.dumps(r), encoding="utf-8")
                log("   ", describe(jobs[i]), "->", f"{r['pass_rate']:.1%}")
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


def describe(job: dict) -> str:
    skip = {"kind", "positions", "chargers"}
    return job["kind"] + " " + " ".join(f"{k}={v}" for k, v in job.items() if k not in skip)
