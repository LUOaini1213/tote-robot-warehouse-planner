"""results/*.json -> the short strings used in the README, the documents and the page.

Sentences that would only be true for certain results are guarded by ``must()``: if a new run changes the
picture, building the texts stops with a message instead of publishing something that is no longer so.
"""
from __future__ import annotations

import csv
from decimal import ROUND_HALF_UP, Decimal

from . import layout as L
from . import steps
from .common import RESULTS, ROOT, load_param_table, load_params, read_json
from .excel import label
from .planner import evaluate

# clearer names where the label in the parameter table is too short to stand alone
NAMES = {"manual_rate": "人工一小时拣几行", "price_robot": "机器人单价", "lines_day": "单量（一半到两倍）", "price_software": "软件和对接的费用",
         "rent": "租金", "price_position": "一个料箱位的价钱", "t_refill_walk": "人工补货多走的路", "t_line": "拣货台拣一行的时间",
         "maint": "每年的维护费", "wage": "时薪", "t_unit": "多拿一件的时间", "t_hand": "拣货台交接料箱的时间", "price_station": "一个拣货台的价钱"}


def name_of(key: str) -> str:
    return NAMES.get(key, label(key)[0])


def half_up(v, d=0):
    """742.5 -> 743, as in Excel and on the page (Python's own formatting would give 742)."""
    return Decimal(repr(float(f"{v:.10g}"))).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def n0(v):
    return f"{half_up(v):,}"


def n1(v):
    return f"{half_up(v, 1):,}"


def n2(v):
    return f"{half_up(v, 2):,}"


def pct(v, d=1):
    text = f"{half_up(v * 100, d)}%"
    return "100%" if text == "100.0%" else text


def wan(v):
    """Pounds -> 万 (10,000), one decimal."""
    return n1(v / 1e4)


def kilo(v):
    """Pounds -> thousands for the English texts."""
    return n0(v / 1e3)


def clock(h):
    """18.43 -> 18:26"""
    m = int(round(h * 60))
    return f"{m // 60}:{m % 60:02d}"


def years(v):
    return "回不了本" if v is None else f"{n0(v)} 年"


def must(ok: bool, what: str) -> None:
    if not ok:
        raise AssertionError(f"this sentence is no longer true, rewrite it: {what}")


def value_text(key: str, v: float) -> str:
    if key == "manual_rate":
        return f"{n0(v)} 行"
    unit = "" if key == "lines_day" else label(key)[1]
    if unit == "" and key in ("fill", "uptime", "station_util", "paid_ratio", "night_extra", "install", "maint", "soft_fee"):
        return pct(v, 0)
    text = n0(v) if abs(v) >= 100 else f"{v:g}"
    return f"{text} {unit}".strip() + (" 行" if key == "lines_day" else "")


def optional(name: str, default):
    f = RESULTS / f"{name}.json"
    return read_json(f) if f.exists() else default


def sources() -> dict[str, dict]:
    with open(ROOT / "data" / "sources.csv", encoding="utf-8", newline="") as fh:
        return {r["id"]: r for r in csv.DictReader(fh)}


def svg_hours(share: list[float], first_hour: int = 8) -> str:
    """Bar chart for the printed documents: share of the day's order lines per hour."""
    w, h, left, base = 330, 118, 6, 98
    top, step = max(share), (w - left) / len(share)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="一天里订单行几点到">']
    for i, v in enumerate(share):
        x, y = left + i * step, base - v / top * 78
        out.append(f'<path d="M{x + 3:.1f} {base}V{y + 3:.1f}q0 -3 3 -3h{step - 12:.1f}q3 0 3 3V{base}z" fill="#257de0"/>')
        if v in (top, share[0], share[-1]):
            out.append(f'<text x="{x + step / 2:.1f}" y="{y - 5:.1f}" font-size="9.5" text-anchor="middle" fill="#1c232b">{v * 100:.0f}%</text>')
        out.append(f'<text x="{x + step / 2:.1f}" y="{base + 13}" font-size="9" text-anchor="middle" fill="#5c6570">{first_hour + i}:00</text>')
    out.append(f'<line x1="{left}" x2="{w}" y1="{base}" y2="{base}" stroke="#d9dee4"/></svg>')
    return "".join(out)


def svg_plan(lay: dict, robots: int, words: dict) -> str:
    """The floor plan as a small vector picture for the proposals. Same geometry as the DXF, metres."""
    from .drawing import ROBOT_LEN, ROBOT_WID, robot_parking
    top, side, w = lay["rack_length"] + L.REAR_MARGIN, L.SIDE_MARGIN, lay["hall_w"]
    h = lay["hall_d"]
    X, Y = (lambda v: v + side), (lambda v: top - v)
    box = lambda x, y, a, b, style: f'<rect x="{x:.2f}" y="{y:.2f}" width="{a:.2f}" height="{b:.2f}" {style}/>'  # noqa: E731
    text = lambda x, y, s, size=1.0, a="middle", c="#1c232b": f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" text-anchor="{a}" fill="{c}">{s}</text>'  # noqa: E731
    out = [f'<svg viewBox="-0.4 -1.9 {w + 3.1:.1f} {h + 4.6:.1f}" width="100%" role="img" aria-label="{words["title"]}">',
           box(0, 0, w, h, 'fill="none" stroke="#1c232b" stroke-width="0.12"')]
    pitch, free = lay["aisle_pitch"], lay["aisle_pitch"] - 2 * L.RACK_DEPTH - L.BACK_GAP
    for a in range(lay["aisles"]):
        left = a * pitch + L.BACK_GAP / 2
        for x in (left, left + L.RACK_DEPTH + free):
            out += [box(X(x), Y((b + 1) * 2.5) + 0.05, L.RACK_DEPTH, 2.4, 'fill="#8fb0d6"') for b in range(lay["bays"])]
    for xs, name, color in ((lay["refill_x"], words["refill"], "#9aa5b1"), (lay["station_x"], words["station"], "#00a888")):
        for x in xs:
            out += [box(X(x) - 1.7, Y(-L.FRONT_LANE), 3.4, 0.8, f'fill="{color}"'), text(X(x), Y(-L.FRONT_LANE - 2.4), name)]
    for x in lay["charger_x"]:
        out.append(box(X(x) - 0.6, Y(-L.FRONT_LANE - 0.2), 1.2, 2.3, 'fill="none" stroke="#d28e05" stroke-width="0.1"'))
    out.append(text(X(sum(lay["charger_x"]) / len(lay["charger_x"])), Y(-L.FRONT_LANE - 3.9), words["charger"]))
    for x, y in robot_parking(lay, robots):
        out.append(box(X(x) - ROBOT_WID / 2, Y(y) - ROBOT_LEN / 2, ROBOT_WID, ROBOT_LEN, 'rx="0.2" fill="#f47230"'))
    out += [text(w / 2, -0.6, words["width"]), f'<text transform="translate({w + 1.5:.2f} {h / 2:.2f}) rotate(90)" font-size="1" text-anchor="middle" fill="#1c232b">{words["depth"]}</text>',
            text(0, h + 1.5, words["legend"], 0.95, "start", "#5c6570"), "</svg>"]
    return "".join(out)


def facts() -> dict:
    d, m, s, plans, growth, scale, money, sens, check, selfc, formula = (steps.load(k) for k in (
        "demand", "manual", "search", "plans", "growth", "scale", "cost", "sensitivity", "check_year", "selfcheck", "formula"))
    p, table, x = load_params(), load_param_table(), steps.inputs()
    f: dict[str, str] = {}
    fx = p["fx"]

    # orders, first year
    f.update(days1=n0(d["trading_days"]), orders1=n0(d["orders"]), lines1=n0(d["lines"]), products1=n0(d["products_sold"]),
             day_mean=n0(d["lines_per_day"]["mean"]), day_median=n0(d["lines_per_day"]["median"]), day_p95=n0(d["lines_per_day"]["p95"]), day_max=n0(d["lines_per_day"]["max"]),
             orders_day=n0(d["orders_per_day"]["mean"]), orders_day_p95=n0(d["orders_per_day"]["p95"]), orders_day_max=n0(d["orders_per_day"]["max"]),
             per_order=n0(d["lines_per_order"]["mean"]), per_order_median=n0(d["lines_per_order"]["median"]), per_order_max=n0(d["lines_per_order"]["max"]),
             hour_mean=n0(d["lines_per_hour"]["mean"]), hour_p95=n0(d["lines_per_hour"]["p95"]), hour_max=n0(d["lines_per_hour"]["max"]),
             pace=n0(d["needed_pace"]["p95"]), spread=n0(d["p95_day_spread_over_hours"]), units_line=n1(d["units_per_line"]),
             top20=pct(d["top_share"]["20"], 0), top5=pct(d["top_share"]["5"], 0), bulk_lines=pct(d["bulk_line_share"]), bulk_units=pct(d["bulk_unit_share"], 0),
             refills=n0(d["refill_totes_per_day"]["mean"]), refills_p95=n0(d["refill_totes_per_day"]["p95"]), peak_ratio=n1(d["p95_day_over_mean"]),
             big_orders=n0(d["busiest_hour"]["big_orders"]), big_share=pct(d["busiest_hour"]["big_share"], 0), big_size=n0(steps.BIG_ORDER),
             busiest_day1=d["busiest_day"], units_day=n0(d["units_per_day"]["mean"]),
             totes_need=n0(d["storage"]["totes"]), positions_need=n0(d["storage"]["positions_needed"]), products_shelf=n0(d["storage"]["products"]),
             positions_formula_gap=pct(max(abs(q["formula"] / q["counted"] - 1) for q in d["storage"]["formula_check"]), 0))

    # plans
    for k, tag in (("basic", "b"), ("recommended", "r"), ("growth", "g")):
        q, c = plans[k], money["plans"][k]
        y1 = q["first_year"]
        f.update({f"{tag}_robots": n0(q["robots"]), f"{tag}_stations": n0(q["stations"]), f"{tag}_chargers": n0(q["chargers"]),
                  f"{tag}_positions": n0(q["layout"]["positions"]), f"{tag}_aisles": n0(q["layout"]["aisles"]), f"{tag}_bays": n0(q["layout"]["bays"]),
                  f"{tag}_area": n0(c["area"]), f"{tag}_invest": wan(c["invest"]), f"{tag}_invest_rmb": n0(c["invest"] * fx / 1e4), f"{tag}_invest_k": kilo(c["invest"]),
                  f"{tag}_saving": wan(c["saving"]), f"{tag}_payback": years(c["payback"]), f"{tag}_verdict": c["verdict"],
                  f"{tag}_pass1": pct(y1["pass_rate"]), f"{tag}_pass2": pct(check["plans"][k]["pass_rate"]), f"{tag}_volume": f"{q['holds_up_to']:g}",
                  f"{tag}_fail1": n0(y1["days_failed"]), f"{tag}_fail2": n0(check["plans"][k]["days_failed"]),
                  f"{tag}_worst1": clock(y1["worst_done_h"]), f"{tag}_worst2": clock(check["plans"][k]["worst_done_h"]),
                  f"{tag}_first_fail": n0(q["fewest_lines_failed"]) if q["fewest_lines_failed"] else "没有失败的日子"})
    g0 = plans["growth"]["growth"][0]
    f.update(g_pass_grown=pct(g0["pass_rate"]), growth=f"{growth['volume']:g}", g_extra=n0(plans["growth"]["robots"] - plans["recommended"]["robots"]))
    r, y1, y2, c = plans["recommended"], plans["recommended"]["first_year"], check["plans"]["recommended"], money["plans"]["recommended"]
    lay = r["layout"]
    f.update(r_hall_w=n1(lay["hall_w"]), r_hall_d=n1(lay["hall_d"]), r_racks=n0(2 * lay["aisles"] * lay["bays"]), r_levels=n0(lay["levels"]),
             order_median=n0(y1["order_min_median"]), order_p95=n0(y1["order_min_p95"]), within60=pct(y1["orders_within_60min"], 0),
             peak_clear=n0(y1["peak_clear_min_median"]), peak_clear_p95=n0(y1["peak_clear_min_p95"]),
             busy=pct(y1["robot_busy_share"], 0), waiting=pct(y1["robot_wait_share_of_busy"], 0), charging=pct(y1["robot_charge_share"], 0),
             hits=n2(y1["lines_per_visit"]), per_trip=n1(y1["totes_per_trip"]), picker_busy=pct(y1["picker_busy_share"], 0), shelf_peak=n0(y1["shelf_peak"]),
             seeds=(f"4 次都是 {pct(r['other_seeds'][0])}" if len({pct(q) for q in r["other_seeds"]}) == 1 else
                    f"{pct(min(r['other_seeds']))} 到 {pct(max(r['other_seeds']))}") + " 的日子按时做完，没赶上的日子不完全一样", one_less=pct(r["one_robot_less"]),
             formula_robots=n0(s["formula_choice"]["robots"]), formula_stations=n0(s["formula_choice"]["stations"]), rate=n0(s["formula_choice"]["rate"]))
    for i, b in enumerate(s["basis"]):
        f.update({f"basis{i}_flow": n0(b["lines_per_hour"]), f"basis{i}_robots": n0(b["robots"]), f"basis{i}_stations": n0(b["stations"]),
                  f"basis{i}_invest": wan(b["invest"]), f"basis{i}_pass": pct(b["pass_rate"]) if "pass_rate" in b else "没有算"})

    small, large = (evaluate({**x, "units_tote": table["units_tote"][q]}) for q in ("low", "high"))
    must(min(q["robot_total"] - q["manual_total"] for q in (small, large)) > 0, "the size of a tote does not change the verdict")
    f.update(tote_low_extra=wan(small["robot_total"] - small["manual_total"]), tote_high_extra=wan(large["robot_total"] - large["manual_total"]))
    f["rate_year"] = n0((d["lines_per_day"]["mean"] / y1["lines_per_visit"] + d["refill_totes_per_day"]["mean"]) / r["robots"] / 10)
    few = check["late_with_few_lines"]
    must(len(few) == 1 and few[0]["lines_last_hour"] > few[0]["lines"] / 2, "one day of year two was late with few lines, because most came just before the cut-off")
    f.update(few_day=few[0]["day"], few_lines=n0(few[0]["lines"]), few_last=n0(few[0]["lines_last_hour"]), few_done=clock(few[0]["done_h"]))
    f["r_at_110"] = pct(next(q["pass_rate"] for q in r["growth"] if q["volume"] == 1.1))

    f["station_rate"] = n0(3600 / evaluate(x)["t_station"])

    # manual warehouse
    a, b = m["popular"]["chosen"], m["random"]["chosen"]
    f.update(m_rate=n0(m["manual_rate"]), m_rate_random=n0(b["lines_per_hour"]), m_rate_paid=n0(m["manual_rate"] * p["paid_ratio"]), m_people=n0(a["pickers"]),
             m_pass1=pct(a["pass_rate"]), m_pass2=pct(check["plans"]["manual"]["pass_rate"]), m_area=n0(c["manual_area"]), m_order_median=n0(a["order_min_median"]),
             m_order_p95=n0(a["order_min_p95"]), place_gain=pct(b["busy_h_per_day"] / a["busy_h_per_day"] - 1, 0), place_saving=wan(money["place_best_sellers"]["saving_per_year"]),
             place_saving_k=kilo(money["place_best_sellers"]["saving_per_year"]), m_metres=n1(a["metres_per_line"]), m_metres_random=n1(b["metres_per_line"]))

    # money, recommended plan
    labour, keep = c["manual_labour"] - c["robot_labour"], c["maintenance"] + c["power"]
    alone, slow = money["alone"], money["place_best_sellers"]
    f["gross_saved"] = wan(labour + c["manual_rent"] - c["robot_rent"])
    f["gross_saved_k"] = kilo(labour + c["manual_rent"] - c["robot_rent"])
    f.update(payback=n0(c["payback"]), saving_rmb=n1(c["saving"] * fx / 1e4), saving_k=kilo(c["saving"]), labour_saved=wan(labour), labour_saved_k=kilo(labour), upkeep=wan(keep),
             upkeep_k=kilo(keep), rent_saved=wan(c["manual_rent"] - c["robot_rent"]), rent_saved_k=kilo(c["manual_rent"] - c["robot_rent"]),
             people_h=n1(c["people_h"]), manual_h=n1(c["manual_h"]), hours_saved=n1(c["manual_h"] - c["people_h"]), hour_cost=n1(c["hour_cost"]), wage=f"{p['wage']:.2f}",
             robot_year=wan(c["robot_year"]), manual_year=wan(c["manual_year"]), robot_year_k=kilo(c["robot_year"]), manual_year_k=kilo(c["manual_year"]),
             robot_labour=wan(c["robot_labour"]), manual_labour=wan(c["manual_labour"]), robot_rent=wan(c["robot_rent"]), manual_rent=wan(c["manual_rent"]),
             maintenance=wan(c["maintenance"]), power=wan(c["power"]), robot_labour_k=kilo(c["robot_labour"]), manual_labour_k=kilo(c["manual_labour"]),
             robot_rent_k=kilo(c["robot_rent"]), manual_rent_k=kilo(c["manual_rent"]), maintenance_k=kilo(c["maintenance"]), power_k=kilo(c["power"]),
             robot_total=wan(c["robot_total"]), manual_total=wan(c["manual_total"]), extra_total=wan(c["robot_total"] - c["manual_total"]),
             extra_total_k=kilo(c["robot_total"] - c["manual_total"]), equip=wan(c["equip"]), racks=wan(c["racks"]), area_saved=pct(1 - c["area"] / c["manual_area"], 0),
             life=f"{p['life']:g}", fx=n2(fx), price_robot=wan(p["price_robot"]), price_robot_rmb=n0(p["price_robot"] * fx / 1e4), price_robot_k=kilo(p["price_robot"]),
             price_low=wan(table["price_robot"]["low"]), price_high=wan(table["price_robot"]["high"]), kinds_assumed=n0(sum(q["kind"] == "假设" for q in table.values())),
             kinds_public=n0(sum(q["kind"] != "假设" for q in table.values())), no_space_payback=years(money["without_space_value"]["payback"]),
             no_space_saving=wan(money["without_space_value"]["saving"]),
             random_payback=years(slow["robot_payback_against_random"]))
    for k in ("manual_rate", "wage"):
        for t in ("5", f"{p['life']:g}"):
            v = alone[k][t] if t in alone[k] else alone[k][f"{float(t)}"]
            must(v is not None, f"some value of {k} would pay back in {t} years")
            f[f"need_{k}_{'5' if t == '5' else 'life'}"] = n0(v)
    f["rent_limit"] = n0(money["rent_limit_per_robot_month"])

    # what matters most
    top = [q for q in sens["swings"] if not q.get("part_of")]        # not the single steps of manual picking, but the rate as a whole
    f.update(top1=name_of(top[0]["key"]), top2=name_of(top[1]["key"]), top3=name_of(top[2]["key"]),
             mc5=pct(sens["all_at_once"]["within_5_years"]), mclife=pct(sens["all_at_once"]["within_life"]), mcn=n0(sens["all_at_once"]["draws"]),
             mclife2=pct(sens["all_at_once_double_volume"]["within_life"]), mcinputs=n0(sens["all_at_once_inputs"]),
             mceven=pct(sens["all_at_once_even"]["within_life"]))
    for i, q in enumerate(sens["ladder"]):
        f.update({f"step{i}_robots": n0(q["robots"]), f"step{i}_payback": years(q["payback"]), f"step{i}_invest": wan(q["invest"]), f"step{i}_verdict": q["verdict"]})

    # two shifts and bigger volumes
    t = scale["two_shifts_chosen"]
    must(t is not None, "a two-shift configuration meets the rule")
    must(d["busiest_hour"]["lines"] == d["lines_per_hour"]["max"] and d["busiest_hour"]["big_share"] > 0.9, "the busiest hour is a handful of very large orders")
    two = evaluate({**x, "shifts": 2, "hours_shift": 8, "aisles": r["aisles"], "stations": t["stations"], "robots": t["robots"]})
    f.update(two_robots=n0(t["robots"]), two_stations=n0(t["stations"]), two_pass=pct(t["pass_rate"]), two_invest=wan(two["invest"]), two_payback=years(two["payback"]),
             two_formula=n0(scale["two_shifts_formula"]["robots"]))
    for q in scale["volume"]:
        e = q["enough"] or q["tries"][-1]                               # the largest fleet that was tried, if none was enough
        must(q["enough"] is not None or q["volume"] > 3, f"one of the tried fleets is enough at {q['volume']} times the volume")
        f.update({f"v{q['volume']}_formula": n0(q["formula_robots"]), f"v{q['volume']}_robots": n0(e["robots"]), f"v{q['volume']}_payback": n0(e["payback"]),
                  f"v{q['volume']}_pass": pct(e["pass_rate"]), f"v{q['volume']}_rate": n0(q["manual_rate"])})

    # second year
    d2 = check["demand"]
    f.update(days2=n0(d2["trading_days"]), lines2=n0(d2["lines"]), day2_mean=n0(d2["lines_per_day"]["mean"]), day2_p95=n0(d2["lines_per_day"]["p95"]),
             day2_max=n0(d2["lines_per_day"]["max"]), pace2=n0(d2["needed_pace"]["p95"]), pace_up=pct(d2["needed_pace"]["p95"] / d["needed_pace"]["p95"] - 1, 0),
             day_up=pct(d2["lines_per_day"]["mean"] / d["lines_per_day"]["mean"] - 1, 0), p95_up=pct(d2["lines_per_day"]["p95"] / d["lines_per_day"]["p95"] - 1, 0),
             order2_median=n0(y2["order_min_median"]))
    by = y2["failed_by_month"]
    late = {k: v for k, v in by.items() if k >= "2011-09"}
    f.update(fail2_autumn=n0(sum(v[1] for v in late.values())), fail2_total=n0(sum(v[1] for v in by.values())))

    # sentences that depend on how the numbers came out
    met = y2["pass_rate"] >= r["target"]
    f["second_verdict"] = "达到了事先定的 95% 的标准。" if met else (
        f"没有达到事先定的 95%。它只按第一年的单量配，没有余量：没赶上的 {f['fail2_total']} 天里，有 {f['fail2_autumn']} 天在单量大涨的 2011 年 9 月以后。"
        f"预留增长方案在第二年是 {f['g_pass2']}，够用。")
    f["second_verdict_en"] = "That meets the 95% target set beforehand." if met else (
        f"That misses the 95% target set beforehand: the plan has no spare capacity, and {f['fail2_autumn']} of the {f['fail2_total']} late days came after August 2011, "
        f"when volume had grown. The larger plan copes ({f['g_pass2']}).")
    if not met:
        must(check["plans"]["growth"]["pass_rate"] >= 0.95, "the larger plan copes with year two")
    f.update({f"{tag}_invest_k": kilo(money["plans"][k]["invest"]) for k, tag in (("basic", "b"), ("recommended", "r"), ("growth", "g"))})
    f.update({f"basis{i}_invest_k": kilo(b_["invest"]) for i, b_ in enumerate(s["basis"])})
    f.update(robot_total_k=kilo(c["robot_total"]), manual_total_k=kilo(c["manual_total"]), two_payback_n=n0(two["payback"]), price_low_k=kilo(table["price_robot"]["low"]),
             price_high_k=kilo(table["price_robot"]["high"]), power_pounds=n0(c["power"]),
             power_share=pct(c["power"] / c["invest"]), wage_up=pct(12.71 / 8.21 - 1, 0), robot_up=pct(11.7 / 9.7 - 1, 0))
    g = sens["grid"]
    at = lambda sh: g["payback"][sh][g["manual_rates"].index(60)][g["volumes"].index(1)]  # noqa: E731
    f.update(grid60=n1(at("one_shift")), grid60two=n1(at("two_shifts")))
    must(at("two_shifts") <= 5, "two shifts and 60 lines an hour pay back within five years")
    cheap = alone["price_robot"][str(int(p["life"]))]
    f["price_sentence"] = (f"就算机器人不要钱，{f['life']} 年内也回不了本。" if cheap is None else
                           f"一台要从 {f['price_robot']} 万英镑降到约 {n0(cheap)} 英镑，{f['life']} 年内才回得了本。")
    flips = [name_of(q["key"]) for q in top if min(q["extra_cost"]) < 0]
    f["flip_sentence"] = ("单独改就能翻盘的有：" + "、".join(flips) + "。") if flips else "没有哪一个单独改了就能翻盘。"
    v2, v3, v5 = scale["volume"]
    must(min(q["enough"]["payback"] for q in (v2, v3)) > p["life"], "two or three times the volume still does not pay back within the life")
    must(v3["enough"]["payback"] < c["payback"] and v3["manual_rate"] < v2["manual_rate"] < m["manual_rate"], "with more orders people pick more slowly and the payback gets shorter")
    must(t["robots"] == scale["two_shifts_formula"]["robots"] and t["chargers"] == scale["two_shifts_formula"]["chargers"], "with two shifts the simulation wants what the formula says")
    one = scale["two_shifts_one_charger"]
    must(one["pass_rate"] < 0.95 and t["chargers"] == 2, "with two shifts a single charger is not enough")
    short = v3["enough"]["robots"] - v3["formula_robots"]
    must(short >= v2["enough"]["robots"] - v2["formula_robots"] >= 0 and short > 0, "the formula falls short more at three times the volume than at twice")
    f["formula_short"] = f"3 倍时少 {short} 台"
    five = f"仿真要 {f['v5_robots']} 台左右" if v5["enough"] else f"仿真里加到 {f['v5_robots']} 台还只有 {f['v5_pass']} 的日子按时"
    f["volume_sentence"] = (f"两班：都是 {f['two_formula']} 台，配 {t['chargers']} 个充电桩（只配 1 个时只有 {pct(one['pass_rate'])}，不够）。"
                            f"单量 2 倍：公式 {f['v2_formula']} 台，仿真要 {f['v2_robots']} 台。3 倍：公式 {f['v3_formula']} 台，仿真要 {f['v3_robots']} 台。"
                            f"5 倍：公式 {f['v5_formula']} 台，{five}。单量越大公式少算得越多，所以测算表和网页只在 1 到 3 倍内能参考")
    f["svg_hours"] = svg_hours(d["lines_by_hour_share"])
    full = L.robot_layout(r["positions"], r["aisles"], r["stations"], r["chargers"], p)
    f["svg_plan"] = svg_plan(full, r["robots"], {
        "title": "平面示意图", "refill": "补货台", "station": "拣货台", "charger": "充电", "width": f"{f['r_hall_w']} 米", "depth": f"{f['r_hall_d']} 米",
        "legend": "蓝色是货架，橙色是机器人。带尺寸的图在 drawings/。"})
    f["svg_plan_en"] = svg_plan(full, r["robots"], {
        "title": "Floor plan", "refill": "Refill", "station": "Station", "charger": "Charge", "width": f"{f['r_hall_w']} m", "depth": f"{f['r_hall_d']} m",
        "legend": "Blue: racks. Orange: robots. Dimensioned drawing in drawings/."})
    src = sources()
    f.update({f"url_{k}": v["url"] for k, v in src.items()})

    # checks
    rec = optional("mutations", {"broken": 0, "caught": 0})
    f.update(queue_gap=pct(selfc["largest_difference"]), queue_cases=n0(len(selfc["queues"])), formula_gap=pct(formula["largest_test_error"]), formula_cases=n0(len(formula["test"])),
             mut_all=n0(rec["broken"]), mut_caught=n0(rec["caught"]), tests=n0(optional("tests", {"tests": 0})["tests"]),
             excel_cases=n0(optional("excel_check", {"cases": 0})["cases"]), page_cases=n0(optional("page_check", {"cases": 0})["cases"]),
             excel_formulas=n0(optional("excel_check", {"formulas": 0})["formulas"]),
             excel_real=n0(optional("excel_check", {}).get("spreadsheet_program", {"cases": 0})["cases"]))
    return f


# ---- sentences for the page ------------------------------------------------------------------------
def v3_short(f: dict) -> int:
    return int(f["v3_robots"]) - int(f["v3_formula"])


def page_text(f: dict) -> dict:
    money, sens, plans, film = (steps.load(k) for k in ("cost", "sensitivity", "plans", "film"))
    x = steps.inputs()
    c = money["plans"]["recommended"]
    must(c["verdict"] == "不建议买" and c["saving"] > 0, "the recommended plan saves something but does not pay back within its life")
    grid = sens["grid"]
    one = grid["payback"]["one_shift"]
    here = min(range(len(grid["manual_rates"])), key=lambda i: abs(grid["manual_rates"][i] - x["manual_rate"]))
    row = one[here]
    must(all(v is None or v > x["life"] for v in row), "at today's picking rate no volume pays back within the life")
    good = [(grid["manual_rates"][i], grid["volumes"][j], sh) for sh in ("one_shift", "two_shifts") for i in range(len(grid["manual_rates"])) for j in range(len(grid["volumes"]))
            if grid["payback"][sh][i][j] is not None and grid["payback"][sh][i][j] <= 5]
    must(bool(good), "somewhere in the grid buying is worth it")
    flips = [s for s in sens["swings"] if min(s["extra_cost"]) < 0]
    if flips:
        swing = f"逐个把一个数改到范围的最低和最高，别的不动（单量一变，仓的大小和人工速度跟着变），看 {f['life']} 年里机器人仓比人工仓多花多少。单独改就能翻盘的只有：" + "、".join(name_of(s["key"]) for s in flips) + "。"
    else:
        swing = f"逐个把一个数改到范围的最低和最高，别的不动（单量一变，仓的大小和人工速度跟着变），看 {f['life']} 年里机器人仓比人工仓多花多少。没有哪一个单独改了就能翻盘。"
    filmed = next(r for r in plans["recommended"]["day_rows"] if r[0] == film["day"])
    must(filmed[3], "the filmed day was finished in time")
    late = {r[0][5:] for r in plans["recommended"]["day_rows"] if not r[3]}
    must(all("11-01" <= q <= "12-10" for q in late), "the late days are in November and early December")
    return {
        "why": f"能做，但不划算。电脑仿真里，{f['r_robots']} 台机器人能让第一年 {f['r_pass1']} 的日子按时做完，可是一天平均只有 {f['day_mean']} 行订单，机器人只有 {f['busy']} 的时间在干活；"
               f"人推着小车一小时也能拣 {f['m_rate']} 行。每年省下的人工和租金是 {f['gross_saved']} 万英镑，其中 {f['upkeep']} 万又花在维护、软件和电费上。",
        "hour": f"{film['day']} 这天有 {n0(filmed[1])} 行订单，比第一年 95% 的日子都忙。{film['hour']} 点到 {film['hour'] + 1} 点来了 {n0(film['lines_in_hour'])} 行，"
                f"当场拣完 {n0(film['done_in_hour'])} 行，剩下的随后补上：16 点前到的订单，{clock(filmed[2])} 全部拣完。",
        "year": f"2009 年 12 月到 2010 年 11 月，{f['days1']} 个营业日，每根柱子是一天。平均 {f['day_mean']} 行，最忙 {f['day_max']} 行。推荐方案没赶上的 {f['r_fail1']} 天都在 11 月和 12 月初；要让每一天都赶上，就得为这几天多买机器人，平常闲得更厉害。",
        "when": f"光靠单量变大不够：机器人要跟着加，单量 3 倍时还要约 {f['v3_payback']} 年回本。真正管用的是两件事：人工本来就拣得慢（仓大、走路多），再加上每天开两班，让机器人多干几个小时。",
        "heat_note": f"格子里是用公式算的回本年数。单量 3 倍那一列，公式会少算 {v3_short(f)} 台机器人，实际再久一点。框起来的是最接近这家客户现在情况的格子，其余条件不变。",
        "swing": swing,
        "calc_note": f"单量变大，仓也变大，人工要多走路：仿真里单量 2 倍时一小时拣 {f['v2_rate']} 行，3 倍时 {f['v3_rate']} 行。改单量时，请把人工速度也一起改。"
                     f"公式用仿真核对过每天 {f['day_mean']} 行的 1 到 3 倍，单量大时机器人会少算，{f['formula_short']}。超出这个范围只能当参考。",
        "plan_note": f"按时做完：当天 16 点前到的订单，18 点前全部拣完。预留增长方案按单量是现在的 {f['growth']} 倍来配；也可以先买推荐方案的 {f['r_robots']} 台机器人，货架和场地按它留好，以后再加 {f['g_extra']} 台。",
        "limit": plan_limits(plans),
        "limits": [
            f"数据里没有商品的尺寸和重量，一个料箱装 60 件是假设。只装 30 件，{f['life']} 年里要多花 {f['tote_low_extra']} 万英镑；装 120 件，多花 {f['tote_high_extra']} 万。结论不变。",
            "设备价钱查不到公开报价，都是假设，给了范围。拿到报价后在上面的测算器里换掉。",
            "订单是 2009 到 2011 年的，时间用的是发票时间。人工、电价和租金用的是 2026 年的数。",
            f"仿真没有算通道口的拥挤、去充电的路和商品缺货，机器人在这里比实际要快一点。就算这样还是要 {f['payback']} 年回本，实际多半更久。",
            "人工仓一小时拣多少行也是算出来的，不是实测。先去现场量这个数，它对结论的影响很大。",
        ]}


def plan_limits(plans: dict) -> dict:
    """When does each plan stop being enough? In lines per day, from the simulated days."""
    out = {}
    for k, q in plans.items():
        rows = [(r[1], r[3]) for r in q["day_rows"]]
        if k == "growth":
            out[k] = f"单量超过现在的 {q['holds_up_to']:g} 倍"
            continue
        first = q["fewest_lines_failed"]
        over = [ok for n, ok in rows if n >= first]
        out[k] = f"一天超过 {n0(first)} 行就可能拖过 18 点；这样的日子第一年有 {len(over)} 天，{len([1 for ok in over if not ok])} 天没赶上"
    return out


def checks() -> list[list[str]]:
    f = facts()
    check = steps.load("check_year")["plans"]["recommended"]
    second = f"{f['r_pass2']} 的日子按时做完，" + ("达到" if check["met"] else "没有达到") + " 95% 的标准"
    return [
        ["仿真程序", f"和排队论公式比 {f['queue_cases']} 种情况", f"最多差 {f['queue_gap']}（事先定的标准是 5%）"],
        ["粗算公式", f"和仿真比 {f['formula_cases']} 种没有用来校准的配置", f"最多差 {f['formula_gap']}（标准是 15%）"],
        ["推荐方案", "定好以后才打开第二年的真实订单，看完没有再改", second],
        ["测算表和这个网页", f"各拿 {f['excel_cases']} 组输入和 Python 比，另有 {f['excel_real']} 组用 Excel 软件打开算", "结果一样"],
        ["图纸", "数一遍图上的货架、机器人、拣货台、充电桩", "和方案一样"],
        ["检查本身", f"故意改坏 {f['mut_all']} 处代码", f"{f['mut_caught']} 处被测试发现"]]
