"""Paths, parameters and small helpers shared by every step."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
ORDERS = ROOT / "data" / "orders"

# The first year is for designing. The second year is opened once, at the very end.
FIRST_DAY, SPLIT_DAY, LAST_DAY = "2009-12-01", "2010-12-01", "2011-12-09"


def read_json(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _clean(x):
    """Round floats so that results files are short and stable, and turn numpy types into plain ones."""
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if hasattr(x, "item"):
        x = x.item()
    if isinstance(x, float):
        if x != x or x in (float("inf"), float("-inf")):
            return None
        return float(f"{x:.6g}")
    return x


def write_json(path, obj) -> dict:
    obj = _clean(obj)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return obj


def load_params() -> dict:
    """{name: base value} from config/params.json."""
    return {k: v["base"] for k, v in read_json(ROOT / "config" / "params.json")["params"].items()}


def load_param_table() -> dict:
    return read_json(ROOT / "config" / "params.json")["params"]
