"""Recompute everything: python scripts/run_all.py [--only step ...] [--fresh]

Finished simulation jobs are kept in _tmp/cache, so a run that was interrupted picks up where it stopped.
--fresh throws them away first.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "2")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toteplan.jobs import CACHE  # noqa: E402
from toteplan.steps import STEPS  # noqa: E402


def all_steps() -> dict:
    steps = dict(STEPS)
    try:
        from toteplan.outputs import OUTPUTS
        steps.update(OUTPUTS)
    except ImportError:
        pass
    return steps


if __name__ == "__main__":
    steps = all_steps()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", nargs="*", choices=list(steps), help="run only these steps, in the given order")
    ap.add_argument("--fresh", action="store_true", help="forget finished simulation jobs")
    a = ap.parse_args()
    if a.fresh:
        shutil.rmtree(CACHE, ignore_errors=True)
    for name in a.only or steps:
        t = time.time()
        print(f"[{name}]", flush=True)
        steps[name]()
        print(f"    done in {time.time() - t:.0f} s", flush=True)
