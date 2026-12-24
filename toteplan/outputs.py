"""Everything people look at: drawing, calculation sheet, web page, documents, README.

Numbers in the texts are never typed by hand: ``facts()`` turns results/*.json into short strings, and the
templates ask for them by name.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import shutil
import subprocess
import zipfile

import numpy as np

from . import drawing, excel, sheet_spec, steps, xlcalc
from . import layout as L
from .common import RESULTS, ROOT, _clean, load_param_table, load_params, read_json, write_json
from .planner import evaluate

DATE = "2026-12-24"
DXF, PDF, PNG = (ROOT / "drawings" / f"layout.{e}" for e in ("dxf", "pdf", "png"))
XLSX = ROOT / "tool" / "robot_warehouse_calculator.xlsx"
PAGE = ROOT / "index.html"


# ---- drawing ---------------------------------------------------------------------------------------
def recommended_layout() -> tuple[dict, dict]:
    s = steps.load("plans")["recommended"]
    return s, L.robot_layout(s["positions"], s["aisles"], s["stations"], s["chargers"], load_params())


def drawing_info(s: dict, lay: dict) -> dict:
    from .facts import n0
    bays = 2 * lay["aisles"] * lay["bays"]
    p = load_params()
    return {
        "scale": 100,
        "table": [("货架（组）", str(bays)), ("料箱位（个）", str(lay["positions"])), ("巷道（条）", str(lay["aisles"])), ("机器人（台）", str(s["robots"])),
                  ("拣货台（个）", str(s["stations"])), ("补货台（个）", "1"), ("充电桩（个）", str(s["chargers"])), ("占地（平方米）", n0(lay["area"]))],
        "notes": ["1. 尺寸单位：毫米。", f"2. 每组货架 {L.PER_BAY} 列 {lay['levels']} 层，放 {L.PER_BAY * lay['levels']} 个料箱。",
                  f"3. 巷道净宽 {p['aisle_robot'] * 1000:.0f}，一次只进一台机器人。", "4. 不含整箱区、打包区和办公室。", "5. 方案图，没有核对消防和地面承重。"],
        "title": "料箱机器人拣货区平面布置", "subtitle": "推荐方案（按真实订单计算，设备尺寸取公开资料）",
        "cells": ["比例 1:100（A2）", "图号 L-01", "绘图 Wenjie Luo", f"日期 {DATE}"]}


def out_drawing() -> None:
    s, lay = recommended_layout()
    doc = drawing.build(lay, s["robots"], drawing_info(s, lay))
    DXF.parent.mkdir(exist_ok=True)
    drawing.save(doc, DXF)
    drawing.render(doc, PDF, PNG)
    write_json(RESULTS / "drawing.json", {"planned": {"rack_bays": 2 * lay["aisles"] * lay["bays"], "stations": s["stations"], "refill_stations": 1,
                                                      "chargers": s["chargers"], "robots": s["robots"]},
                                          "drawn": drawing.count(doc), "positions_per_bay": L.PER_BAY * lay["levels"], "positions": lay["positions"],
                                          "hall_mm": [round(lay["hall_w"] * 1000), round(lay["hall_d"] * 1000)]})


# ---- calculation sheet -----------------------------------------------------------------------------
def tool_inputs() -> dict:
    """The customer of this study. Nothing is fixed by hand: the formulas arrive at the recommended plan."""
    keep = [k for _, g in sheet_spec.INPUT_GROUPS for k in g]
    x = {**steps.inputs(), "aisles_set": 0, "robots_set": 0, "stations_set": 0}
    return {k: x[k] for k in keep}


def picking_pace() -> dict:
    """{volume: how fast the people pick there, compared with today}, from the simulation of the manual warehouse."""
    m = steps.load("manual")
    return {q["volume"]: q["lines_per_hour"] / m["manual_rate"] for q in m["by_volume"]}


def workbook():
    """The calculation sheet as the committed results make it."""
    return excel.build(tool_inputs(), picking_pace())


def python_result(x: dict) -> dict:
    """planner.evaluate() for a set of sheet inputs."""
    y = {k: v for k, v in x.items() if not k.endswith("_set")}
    return evaluate({**y, "aisles": x.get("aisles_set", 0), "robots": x.get("robots_set", 0), "stations": x.get("stations_set", 0)})


def random_inputs(base: dict, rng: random.Random) -> dict:
    """A customer nobody has looked at: every input anywhere in its range."""
    table = load_param_table()
    x = dict(base)
    for k in x:
        if k in table and table[k]["low"] < table[k]["high"]:
            lo, hi = table[k]["low"], table[k]["high"]
            x[k] = rng.randint(int(lo), int(hi)) if k in ("carry", "levels", "shelf_levels", "shifts") else rng.uniform(lo, hi)
    x["lines_day"] *= rng.uniform(0.4, 5)
    x["skus"] = round(x["skus"] * rng.uniform(0.3, 3))
    x["units_line"] *= rng.uniform(0.3, 2.5)
    x["manual_rate"] = rng.uniform(40, 180)
    for k, hi in (("aisles_set", 30), ("robots_set", 40), ("stations_set", 8)):
        x[k] = rng.choice([0, 0, rng.randint(1, hi)])
    return x


SAME = ("moves", "positions", "aisles", "robots", "stations", "refill_stations", "chargers", "area", "manual_area", "people_h", "manual_h", "invest", "saving", "payback",
        "robot_total", "manual_total")


def worst_gap(a: dict, b: dict) -> float:
    """Largest relative difference over the results that matter; 'never paid back' must match exactly."""
    worst = 0.0
    for k in SAME:
        u, v = a[k], b[k]
        if isinstance(u, str) or isinstance(v, str) or math.isinf(u) or math.isinf(v):
            same = (isinstance(u, str) or math.isinf(u)) and (isinstance(v, str) or math.isinf(v))
            worst = max(worst, 0.0 if same else 1.0)
        else:
            worst = max(worst, abs(u - v) / max(1.0, abs(v)))
    return worst


def sheet_results(path, cases: list[dict]) -> list[dict]:
    """Type each case into the saved workbook and let its own formulas work it out."""
    import openpyxl
    where, rows = excel.cells(path)
    wb = xlcalc.Workbook(openpyxl.load_workbook(path))
    out = []
    for x in cases:
        for k, v in x.items():
            wb.set(*where[k], v)
        out.append({k: wb.get(excel.CALC, f"C{rows[k]}") for k in SAME})
    return out


def book_hash(path) -> str:
    """Fingerprint of what is inside a workbook, whatever way the zip was packed."""
    h = hashlib.sha256()
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            h.update(name.encode() + b"\0" + z.read(name))
    return h.hexdigest()


def out_excel() -> None:
    base = tool_inputs()
    excel.save(workbook(), XLSX)
    rng = random.Random(7)
    cases = [base] + [random_inputs(base, rng) for _ in range(300)]
    gaps = [worst_gap(a, python_result(x)) for a, x in zip(sheet_results(XLSX, cases), cases)]
    old = read_json(RESULTS / "excel_check.json").get("spreadsheet_program") if (RESULTS / "excel_check.json").exists() else None
    same_file = old is not None and old.get("sha256") == book_hash(XLSX)         # a check of another version of the file does not count
    write_json(RESULTS / "excel_check.json", {"cases": len(cases), "largest_difference": max(gaps), "formulas": len(xlcalc.formula_cells(workbook())),
                                              **({"spreadsheet_program": old} if same_file else {})})


# ---- web page --------------------------------------------------------------------------------------
def page_script() -> str:
    """The formulas as the page runs them."""
    return sheet_spec.JS_FUNCTIONS + "\nfunction evaluate(x) {\n" + sheet_spec.javascript() + "\n}"


FILM_DAY, FILM_HOUR = "2010-11-04", 14        # busier than 95% of the first year, still finished in time; 14:00 is its busiest hour


def out_film() -> None:
    from .jobs import site_for
    from .replay import film_hour
    plan = steps.load("plans")["recommended"]
    spec = {k: plan[k] for k in ("positions", "aisles", "stations", "chargers", "robots")}
    row = next(r for r in plan["day_rows"] if r[0] == FILM_DAY)
    assert row[3] and row[1] >= np.percentile([r[1] for r in plan["day_rows"]], 95), "pick another day for the replay"
    site, _ = site_for({"part": "design"})
    write_json(RESULTS / "film.json", film_hour(site, spec, site.w.days.index(FILM_DAY), FILM_HOUR))


def swing_rows() -> list[dict]:
    from .facts import name_of, value_text
    out = []
    for r in [q for q in steps.load("sensitivity")["swings"] if not q.get("part_of")][:10]:
        name = name_of(r["key"])
        out.append({"name": name, "low_text": value_text(r["key"], r["low"]), "high_text": value_text(r["key"], r["high"]),
                    **{k: r[k] for k in ("extra_cost", "base_extra_cost", "robots")}})
    return out


def page_data() -> dict:
    from .facts import checks, facts, page_text
    from .replay import LANE_Y
    plans, cost, sens, check = (steps.load(k) for k in ("plans", "cost", "sensitivity", "check_year"))
    slim = {k: {**{q: v[q] for q in ("robots", "stations", "chargers", "growth", "layout")}, "first_year": {"pass_rate": v["first_year"]["pass_rate"]}}
            for k, v in plans.items()}
    g = sens["grid"]
    x = steps.inputs()
    here = [min(range(len(g["manual_rates"])), key=lambda i: abs(g["manual_rates"][i] - x["manual_rate"])), g["volumes"].index(1)]
    f = facts()
    return _clean({"x": tool_inputs(), "fx": load_params()["fx"], "plans": slim, "cost": {"plans": cost["plans"]}, "film": steps.load("film"),
                   "grid": g, "here": here, "swings": swing_rows(), "check": {k: {"pass_rate": v["pass_rate"]} for k, v in check["plans"].items()},
                   "checks": checks(), "text": page_text(f), "start_at": 1500, "lane_y": LANE_Y, "days": plans["recommended"]["day_rows"],
                   "mean_lines": steps.load("demand")["lines_per_day"]["mean"]})


def page_html() -> str:
    """The page, built from the template, the shared formulas and the committed results."""
    t = (ROOT / "templates" / "page.html").read_text(encoding="utf-8")
    data = json.dumps(page_data(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = t.replace("__JSFUNCS__\nfunction evaluate(x) {\n__FORMULAS__\n}", page_script()).replace("__DATA__", data)
    assert "__" not in re.sub(r'<script id="data".*?</script>', "", html, flags=re.S), "placeholder left in the page"
    return html


def out_page() -> None:
    PAGE.write_text(page_html(), encoding="utf-8", newline="\n")


def node_results(cases: list[dict]) -> list[dict]:
    """Run the formulas inside index.html with Node."""
    html = PAGE.read_text(encoding="utf-8")
    code = html.split("/* formulas:start */")[1].split("/* formulas:end */")[0]
    script = code + "\nconst c = JSON.parse(require('fs').readFileSync(0, 'utf8'));" \
        + "console.log(JSON.stringify(c.map((x) => { const r = evaluate(x); if (!isFinite(r.payback)) r.payback = 'never'; return r; })));"
    done = subprocess.run([shutil.which("node"), "-e", script], input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)


def out_page_check() -> None:
    base = tool_inputs()
    rng = random.Random(8)
    cases = [base] + [random_inputs(base, rng) for _ in range(300)]
    gaps = [worst_gap(a, python_result(x)) for a, x in zip(node_results(cases), cases)]
    write_json(RESULTS / "page_check.json", {"cases": len(cases), "largest_difference": max(gaps)})


# ---- texts -----------------------------------------------------------------------------------------
def fill(template: str, f: dict) -> str:
    """{{name}} -> fact. A name nobody knows is an error."""
    def one(m):
        if m[1] not in f:
            raise KeyError(f"unknown fact {m[1]!r}")
        return str(f[m[1]])
    return re.sub(r"\{\{(\w+)\}\}", one, template)


TEXTS = {"README.md": "README.md", "proposal_zh.html": "docs/src/proposal_zh.html", "proposal_en.html": "docs/src/proposal_en.html",
         "sales_sheet_zh.html": "docs/src/sales_sheet_zh.html", "market_note_zh.html": "docs/src/market_note_zh.html"}


def text_files() -> dict[str, str]:
    """{path: content} of every text that carries numbers."""
    from .facts import facts
    f = facts()
    style = (ROOT / "templates" / "doc.css").read_text(encoding="utf-8")
    return {out: fill((ROOT / "templates" / src).read_text(encoding="utf-8").replace("/*DOC_CSS*/", style), f) for src, out in TEXTS.items()}


def out_texts() -> None:
    for path, text in text_files().items():
        q = ROOT / path
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(text, encoding="utf-8", newline="\n")


OUTPUTS = {"drawing": out_drawing, "excel": out_excel, "film": out_film, "page": out_page, "page_check": out_page_check, "texts": out_texts}
