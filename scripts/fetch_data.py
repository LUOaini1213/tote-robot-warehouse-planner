"""Get the public order data and rebuild data/orders/ from it.

Dataset : Online Retail II, UCI Machine Learning Repository (id 502), CC BY 4.0
Page    : https://archive.ics.uci.edu/dataset/502/online+retail+ii
Cite    : Chen, D. (2012). Online Retail II [Dataset]. https://doi.org/10.24432/C5CG6D

    python scripts/fetch_data.py               # download (45 MB), check SHA-256, rebuild
    python scripts/fetch_data.py --zip PATH    # use a copy you already have

The raw file stays in data/raw/ (not committed). Everything else in this repository reads only
data/orders/, so nobody needs to run this script to reproduce the results.

Cleaning, in this order (the number removed by each rule is written to data/orders/cleaning.json):
  1. the two sheets overlap on 2010-12-01..09: the second copy is dropped
  2. cancelled invoices (number starts with "C")
  3. codes that are not goods (postage, bank fees, manual entries, test items, gift vouchers)
  4. quantity <= 0 (stock write-offs)
  5. price <= 0
Repeated rows of one product in one invoice become one order line. One invoice = one order.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from toteplan.common import ORDERS, write_json  # noqa: E402

URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
RAW = ROOT / "data" / "raw"
SHA256_ZIP = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
SHEETS = ("Year 2009-2010", "Year 2010-2011")
HEADER = ("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country")
NOT_GOODS = {"POST", "DOT", "C2", "C3", "23444", "23574", "M", "D", "S", "B", "ADJUST", "ADJUST2", "BANK CHARGES",
             "AMAZONFEE", "CRUK", "TEST001", "TEST002", "GIFT", "22016"}
RULES = ("sheet_overlap", "cancelled", "not_goods", "quantity_not_positive", "price_not_positive")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rows(zpath: Path):
    """(sheet index, invoice, code, description, quantity, time, price) for every row of the workbook."""
    import openpyxl

    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        if names != ["online_retail_II.xlsx"]:
            raise SystemExit(f"unexpected archive members {names}")
        book = openpyxl.load_workbook(io.BytesIO(z.read(names[0])), read_only=True, data_only=True)
    if tuple(book.sheetnames) != SHEETS:
        raise SystemExit(f"unexpected sheets {book.sheetnames}")
    for k, name in enumerate(SHEETS):
        it = book[name].iter_rows(values_only=True)
        if tuple(next(it)) != HEADER:
            raise SystemExit(f"unexpected header in {name!r}")
        for r in it:
            if any(v is not None for v in r):
                yield k, str(r[0]), str(r[1]).strip().upper(), str(r[2] or "").strip(), int(r[3]), r[4], float(r[5])


def rule(sheet, inv, code, qty, price, first_sheet) -> str | None:
    if sheet == 1 and inv in first_sheet:
        return "sheet_overlap"
    if inv.startswith("C"):
        return "cancelled"
    if code in NOT_GOODS or code.startswith("GIFT_"):
        return "not_goods"
    if qty <= 0:
        return "quantity_not_positive"
    if price <= 0:
        return "price_not_positive"
    return None


def write_gz(path: Path, text: str) -> None:
    with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as z:
        z.write(text.encode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--zip", type=Path, help="use this copy instead of downloading")
    args = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    zpath = RAW / "online_retail_ii.zip"
    if args.zip:
        shutil.copyfile(args.zip, zpath)
    elif not zpath.exists():
        print("downloading", URL)
        req = urllib.request.Request(URL, headers={"User-Agent": "python-urllib"})
        with urllib.request.urlopen(req, timeout=120) as r, open(zpath, "wb") as f:
            shutil.copyfileobj(r, f)
    got = sha256(zpath)
    if got != SHA256_ZIP:
        raise SystemExit(f"SHA-256 mismatch: got {got}")
    print("SHA-256 ok, reading the workbook (about two minutes)")

    removed = dict.fromkeys(RULES, 0)
    first_sheet, orders, names, n = set(), {}, {}, 0
    for sheet, inv, code, desc, qty, when, price in rows(zpath):
        n += 1
        if sheet == 0:
            first_sheet.add(inv)
        why = rule(sheet, inv, code, qty, price, first_sheet)
        if why:
            removed[why] += 1
            continue
        o = orders.setdefault(inv, [when, {}])
        o[0] = min(o[0], when)
        o[1][code] = o[1].get(code, 0) + qty
        names.setdefault(code, desc)
    codes = sorted(names)
    idx = {c: i for i, c in enumerate(codes)}
    seq = sorted(orders, key=lambda inv: (orders[inv][0], inv))
    ORDERS.mkdir(parents=True, exist_ok=True)
    write_gz(ORDERS / "orders.csv.gz", "order,invoice,time\n" + "".join(
        f"{i},{inv},{orders[inv][0]:%Y-%m-%d %H:%M}\n" for i, inv in enumerate(seq)))
    write_gz(ORDERS / "lines.csv.gz", "order,sku,qty\n" + "".join(
        f"{i},{idx[c]},{q}\n" for i, inv in enumerate(seq) for c, q in sorted(orders[inv][1].items())))
    (ORDERS / "skus.csv").write_text("sku,code,description\n" + "".join(
        '{},{},"{}"\n'.format(i, c, names[c].replace('"', "'")) for i, c in enumerate(codes)), encoding="utf-8", newline="\n")
    n_lines = sum(len(o[1]) for o in orders.values())
    write_json(ORDERS / "cleaning.json", {
        "source": URL, "sha256_zip": SHA256_ZIP, "licence": "CC BY 4.0", "accessed": "2026-10-21", "rows_in": n,
        "removed": removed, "rows_kept": n - sum(removed.values()), "orders": len(orders), "order_lines": n_lines,
        "products": len(codes)})
    print(f"{n:,} rows in, {n - sum(removed.values()):,} kept, {len(orders):,} orders, {n_lines:,} lines, {len(codes):,} products")
    return 0


if __name__ == "__main__":
    sys.exit(main())
