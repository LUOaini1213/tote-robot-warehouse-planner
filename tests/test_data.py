import csv

import pandas as pd

from toteplan.common import ORDERS, ROOT, SPLIT_DAY, load_param_table, read_json


def test_order_tables_add_up():
    o = pd.read_csv(ORDERS / "orders.csv.gz", parse_dates=["time"])
    ln = pd.read_csv(ORDERS / "lines.csv.gz")
    sku = pd.read_csv(ORDERS / "skus.csv")
    c = read_json(ORDERS / "cleaning.json")
    assert len(o) == c["orders"] == 39516 and o.order.tolist() == list(range(len(o)))
    assert len(ln) == c["order_lines"] and len(sku) == c["products"] == 4722
    assert c["rows_in"] - sum(c["removed"].values()) == c["rows_kept"] == 1014994
    assert (ln.qty > 0).all() and not ln.duplicated(["order", "sku"]).any() and o.time.is_monotonic_increasing
    # the same counts were found by separate code in another project from the same raw file
    first = ln.order.isin(o.order[o.time < SPLIT_DAY]).sum()
    assert (first, len(ln) - first) == (474763, 517196)


def test_every_parameter_says_where_it_comes_from():
    with open(ROOT / "data" / "sources.csv", encoding="utf-8", newline="") as f:
        src = {r["id"]: r for r in csv.DictReader(f)}
    for k, q in load_param_table().items():
        assert q["low"] <= q["base"] <= q["high"], k
        assert q["kind"] in ("公开", "推算", "假设"), k
        assert set(q["source"].split()) <= set(src), k
        if q["kind"] != "假设":
            assert q["source"], f"{k} claims a public source but names none"
        elif not q["source"]:
            assert q["low"] < q["high"] or k == "shifts", f"{k} is an assumption without a range"
    for r in src.values():
        assert r["url"].startswith("https://") and len(r["accessed"]) == 10, r["id"]
    used = {i for q in load_param_table().values() for i in q["source"].split()}
    texts = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "templates").glob("*"))
    for i in src:
        assert i in used or i in texts or i in ("S01", "M02", "M04"), f"{i} is listed but never used"  # the orders; same pages as M01 and M03
