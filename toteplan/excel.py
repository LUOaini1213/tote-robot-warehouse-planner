"""The calculation sheet (tool/robot_warehouse_calculator.xlsx): live formulas, no pasted results."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .common import ROOT, load_param_table
from .sheet_spec import DATA_INPUTS, INPUT_GROUPS, ROWS, excel
from .xlcalc import Workbook, formula_cells

MAIN, MORE, CALC, SRC, HELP = "测算", "其他参数", "计算过程", "参数来源", "怎么用"
KNOBS = ["lines_day", "shifts", "hours_shift", "wage", "manual_rate", "price_robot", "skus", "rent"]
VOLUMES = [1, 0.5, 1.5, 2, 3]
FONT = "Microsoft YaHei"
INK, SOFT, LINE = "1F2933", "616E7C", "D9DEE4"
F_IN = PatternFill("solid", fgColor="FFF6D6")
F_HEAD = PatternFill("solid", fgColor="E8EEF5")
F_KEY = PatternFill("solid", fgColor="EAF4EC")
EDGE = Border(bottom=Side(style="thin", color=LINE))
PERCENT = {"fill", "uptime", "robot_util", "station_util", "paid_ratio", "night_extra", "install", "maint", "soft_fee", "ni_rate", "pension_rate", "charge_loss"}
WHOLE = {"lines_day", "skus", "days_year", "positions_needed", "positions", "aisles", "bays", "robots", "chargers", "stations", "refill_stations", "manual_aisles",
         "manual_bays", "aisles_set", "robots_set", "stations_set"}
MONEY = {"equip", "racks", "invest", "robot_labour", "maintenance", "power", "robot_rent", "robot_year", "manual_labour", "manual_rent",
         "manual_year", "saving", "robot_total", "manual_total", "price_robot", "price_position", "price_station", "price_charger",
         "price_software", "pay", "ni_from", "pension_from"}


def fmt(key: str) -> str:
    if key in PERCENT:
        return "0.0%" if key in ("ni_rate", "pension_rate", "charge_loss") else "0%"
    if key in MONEY:
        return "#,##0;-#,##0"
    if key in WHOLE:
        return "#,##0"
    if key in ("eta", "hits", "peak_1", "peak_2", "season_ratio", "spare_per_sku", "wage", "hour_cost", "peak"):
        return "0.00"
    return "General" if key in load_param_table() else "#,##0.0"


def spell(key: str, v: float) -> str:
    """A parameter value as text: shares in percent, everything else as it is."""
    if key not in PERCENT:
        return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:g}"
    return f"{v * 100:g}%"


def span(key: str) -> str:
    q = load_param_table()[key]
    return f"{spell(key, q['low'])} 到 {spell(key, q['high'])}" if q["low"] != q["high"] else ""


def label(key: str) -> tuple[str, str]:
    if key in DATA_INPUTS:
        return DATA_INPUTS[key]
    q = load_param_table()[key]
    return q["zh"], q["unit"]


def note(key: str) -> tuple[str, str]:
    """(kind, range or remark)"""
    if key in ("hits", "eta", "robot_util", "manual_rate"):
        return "仿真", {"manual_rate": "先去量一下你们自己的；仿真算的是热销品放近处的仓"}.get(key, "从仿真里来，一般不用改")
    if key.endswith("_set"):
        return "", "0 = 按公式算"
    if key in DATA_INPUTS:
        return "数据", "第一年订单算出来的，换成你们自己的"
    return load_param_table()[key]["kind"], span(key)


def _w(ws, cell, v, bold=False, size=10, color=INK, fill=None, num=None, align=None, wrap=False):
    c = ws[cell]
    c.value = v
    c.font = Font(name=FONT, size=size, bold=bold, color=color)
    if fill:
        c.fill = fill
    if num:
        c.number_format = num
    c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    return c


HEAD = {"lines_day": 7, "manual_rate": 8}       # inputs that change from column to column, with their row on the calculation sheet
FIRST_ROW = 9                                   # where the formulas start


def build(x: dict, pace: dict | None = None) -> openpyxl.Workbook:
    """x: base inputs (steps.inputs()), with *_set overrides (0 = formula). ``pace`` {volume: picking rate of the people at
    that volume, compared with today}: more orders need a bigger building, and there people walk further."""
    x = {"aisles_set": 0, "robots_set": 0, "stations_set": 0, **x}
    pace = {1: 1.0, **(pace or {})}
    book = openpyxl.Workbook()
    main, more, calc, src, help_ = book.active, book.create_sheet(MORE), book.create_sheet(CALC), book.create_sheet(SRC), book.create_sheet(HELP)
    main.title = MAIN
    where: dict[str, str] = {}

    # inputs people change most, on the first sheet
    _w(main, "A1", "料箱机器人仓：要几台、几年回本", True, 16)
    _w(main, "A2", "改黄色格子，右边马上重算。金额是英镑，价钱大多是假设，写在「参数来源」里。", color=SOFT)
    _w(main, "A4", "改这里", True, 12)
    for i, k in enumerate(KNOBS):
        r = 5 + i
        name, unit = label(k)
        _w(main, f"A{r}", name)
        _w(main, f"B{r}", x[k], color="1F4E9E", fill=F_IN, num=fmt(k), align="right")
        _w(main, f"C{r}", unit, color=SOFT)
        where[k] = f"'{MAIN}'!$B${r}"
        for col in "ABC":
            main[f"{col}{r}"].border = EDGE
    dv = DataValidation(type="list", formula1='"1,2"', allow_blank=False, showErrorMessage=True, errorTitle="班次", error="只能填 1 或 2")
    main.add_data_validation(dv)
    dv.add(main[f"B{5 + KNOBS.index('shifts')}"])
    pos = DataValidation(type="decimal", operator="greaterThan", formula1="0", showErrorMessage=True, errorTitle="要大于 0", error="请填大于 0 的数")
    main.add_data_validation(pos)
    for i, k in enumerate(KNOBS):
        if k != "shifts":
            pos.add(main[f"B{5 + i}"])

    # all other inputs
    _w(more, "A1", "其他参数", True, 14)
    _w(more, "A2", "黄色格子可以改。「假设」是查不到出处的数，换成你们自己的报价最好。", color=SOFT)
    for col, t in zip("ABCDE", ("参数", "数值", "单位", "来历", "范围或说明")):
        _w(more, f"{col}4", t, True, fill=F_HEAD)
    r = 5
    for title, keys in INPUT_GROUPS:
        keys = [k for k in keys if k not in KNOBS]
        if not keys:
            continue
        _w(more, f"A{r}", title, True, color=SOFT)
        r += 1
        for k in keys:
            name, unit = label(k)
            kind, text = note(k)
            _w(more, f"A{r}", name)
            _w(more, f"B{r}", x[k], color="1F4E9E", fill=F_IN, num=fmt(k), align="right")
            _w(more, f"C{r}", unit, color=SOFT)
            _w(more, f"D{r}", kind, color=SOFT)
            _w(more, f"E{r}", text, color=SOFT)
            where[k] = f"'{MORE}'!$B${r}"
            for col in "ABCDE":
                more[f"{col}{r}"].border = EDGE
            r += 1

    # the calculation, one column per volume
    _w(calc, "A1", "计算过程", True, 14)
    _w(calc, "A2", "每一行都是公式。C 列是你的方案；右边几列把订单量乘上第 5 行，把人工速度乘上第 6 行（仿真算的：单量大，仓也大，人走得更远）。", color=SOFT)
    _w(calc, "A4", "", fill=F_HEAD)
    _w(calc, "B4", "单位", True, fill=F_HEAD)
    cols = [get_column_letter(3 + i) for i in range(len(VOLUMES))]
    for c, v in zip(cols, VOLUMES):
        _w(calc, f"{c}4", "你的方案" if v == 1 else "单量变化", True, fill=F_HEAD, align="right")
        _w(calc, f"{c}5", v, color="1F4E9E", fill=None if v == 1 else F_IN, num='0.0"倍"', align="right")
        _w(calc, f"{c}6", pace.get(v, 1.0), color="1F4E9E", fill=None if v == 1 else F_IN, num="0%", align="right")
        for k, row in HEAD.items():
            _w(calc, f"{c}{row}", f"={where[k]}*{c}{5 if k == 'lines_day' else 6}", num=fmt(k), align="right")
    _w(calc, "A5", "订单量是现在的几倍")
    _w(calc, "A6", "人工速度是现在的几成")
    for k, row in HEAD.items():
        _w(calc, f"A{row}", label(k)[0])
        _w(calc, f"B{row}", label(k)[1], color=SOFT)
    rows: dict[str, int] = {}
    r = FIRST_ROW
    for key, zh, unit, f in ROWS:
        if key == "#":
            _w(calc, f"A{r}", zh, True, color=SOFT)
            r += 1
            continue
        _w(calc, f"A{r}", zh)
        _w(calc, f"B{r}", unit, color=SOFT)
        for c in cols:
            def ref(n, c=c):
                if n.endswith("_set") and c != "C":             # numbers fixed by hand belong to your own plan only
                    return "0"
                return f"{c}${HEAD[n]}" if n in HEAD else f"{c}{rows[n]}" if n in rows else where[n]
            _w(calc, f"{c}{r}", excel(f, ref), num=fmt(key), align="right")
        for col in ["A", "B", *cols]:
            calc[f"{col}{r}"].border = EDGE
        rows[key] = r
        r += 1

    # results on the first sheet
    out = lambda k, c="C": f"='{CALC}'!{c}{rows[k]}"  # noqa: E731
    _w(main, "E4", "结果", True, 12)
    pb, life = f"'{CALC}'!C{rows['payback']}", where["life"]
    _w(main, "E5", "值不值得买", True)
    _w(main, "F5", f'=IF({pb}="回不了本","不建议买",IF({pb}<=5,"值得买",IF({pb}<={life},"看条件","不建议买")))', True, 12, fill=F_KEY, align="right")
    lines = [("机器人", "robots", "台"), ("拣货台", "stations", "个"), ("补货台", "refill_stations", "个"), ("充电桩", "chargers", "个"), ("料箱位", "positions", "个"),
             ("占地", "area", "平方米"), ("一共要投", "invest", "英镑"), ("每年省下", "saving", "英镑"), ("几年回本", "payback", "年")]
    for i, (zh, k, unit) in enumerate(lines):
        rr = 6 + i
        _w(main, f"E{rr}", zh, k in ("robots", "payback"))
        _w(main, f"F{rr}", out(k), k in ("robots", "payback"), num="#,##0" if k == "area" else fmt(k), fill=F_KEY, align="right")
        _w(main, f"G{rr}", unit, color=SOFT)
        for col in "EFG":
            main[f"{col}{rr}"].border = EDGE
    _w(main, "A15", "两种仓每年各花多少（英镑）", True, 12)
    for col, t in zip("ABC", ("", "机器人仓", "人工仓")):
        _w(main, f"{col}16", t, True, fill=F_HEAD, align="right" if t else None)
    for i, (zh, a, b) in enumerate((("人工", "robot_labour", "manual_labour"), ("租金", "robot_rent", "manual_rent"), ("维护和软件服务", "maintenance", None),
                                    ("电费", "power", None), ("合计", "robot_year", "manual_year"), ("用到设备报废一共花", "robot_total", "manual_total"))):
        rr = 17 + i
        _w(main, f"A{rr}", zh, zh.startswith("合计"))
        _w(main, f"B{rr}", out(a), num="#,##0", align="right")
        _w(main, f"C{rr}", out(b) if b else 0, num="#,##0", align="right")
        for col in "ABC":
            main[f"{col}{rr}"].border = EDGE
    _w(main, "E15", "单量变了会怎样", True, 12)
    for col, t in zip("EFGHIJ", ("每天订单行", "机器人（台）", "投资（英镑）", "每年省（英镑）", "几年回本", "人工一小时拣几行")):
        _w(main, f"{col}16", t, True, fill=F_HEAD, align="right")
    order = sorted(range(len(VOLUMES)), key=lambda i: VOLUMES[i])
    for j, i in enumerate(order):
        rr, c = 17 + j, cols[i]
        for col, k in (("E", "lines_day"), ("J", "manual_rate")):
            _w(main, f"{col}{rr}", f"='{CALC}'!{c}{HEAD[k]}", num="#,##0", align="right")
        for col, k in zip("FGHI", ("robots", "invest", "saving", "payback")):
            _w(main, f"{col}{rr}", out(k, c), num=fmt(k), align="right")
        for col in "EFGHIJ":
            main[f"{col}{rr}"].border = EDGE
    ch = BarChart()
    ch.type, ch.grouping, ch.overlap, ch.gapWidth = "bar", "stacked", 100, 60
    for rr, color in zip(range(17, 21), ("257DE0", "F47230", "00B894", "F2A600")):
        ch.add_data(Reference(main, min_col=1, max_col=3, min_row=rr), from_rows=True, titles_from_data=True)
        ch.series[-1].graphicalProperties.solidFill = color
        ch.series[-1].graphicalProperties.line.solidFill = "FFFFFF"
    ch.set_categories(Reference(main, min_col=2, max_col=3, min_row=16))
    ch.x_axis.delete = ch.y_axis.delete = False
    ch.x_axis.scaling.orientation = "maxMin"                     # robots on top, as in the table
    ch.y_axis.number_format, ch.y_axis.majorGridlines.spPr = "#,##0", GraphicalProperties(ln=LineProperties(solidFill="E2E6EA"))
    ch.legend.position = "b"
    ch.height, ch.width = 5.6, 15
    main.add_chart(ch, "A24")

    # where the numbers come from
    _w(src, "A1", "参数来源", True, 14)
    for col, t in zip("ABCDEFG", ("参数", "取值", "范围", "单位", "来历", "出处编号", "说明")):
        _w(src, f"{col}3", t, True, fill=F_HEAD)
    r = 4
    for k, q in load_param_table().items():
        for col, v in zip("ABCDEFG", (q["zh"], spell(k, q["base"]), span(k), q["unit"], q["kind"], q["source"], q["why"])):
            _w(src, f"{col}{r}", v, wrap=col == "G")
        r += 1
    r += 1
    for col, t in zip("ABCD", ("出处编号", "内容", "网址", "查看日期")):
        _w(src, f"{col}{r}", t, True, fill=F_HEAD)
    for s in csv.DictReader(io.StringIO((ROOT / "data" / "sources.csv").read_text(encoding="utf-8"))):
        r += 1
        for col, v in zip("ABCD", (s["id"], f"{s['what']}：{s['value_used']}", s["url"], s["accessed"])):
            _w(src, f"{col}{r}", v)

    help_lines = [
        ("怎么用", True), ("1. 在「测算」里改黄色格子：订单量、班次、时薪、人工拣货速度、机器人价钱。右边的台数和回本年限会跟着变。", False),
        ("2. 其余参数在「其他参数」里，每个都写了来历。标「假设」的，拿到报价后请换掉。", False),
        ("3. 「计算过程」里每一步都是公式，可以顺着看。想自己指定台数，在「其他参数」最下面填；填 0 就按公式算。", False),
        ("看结果时要知道", True), ("1. 这是粗算。它和仿真的产量相差多少，见仓库 README 里的核对表。", False),
        ("2. 公式只用仿真核对过每天约 1500 到 4600 行、一班或两班的情况。单量越大，机器人越容易少算（约一成），超出这个范围只能当参考。", False),
        ("3. 单量变大，仓也变大，人工要多走路、会变慢。「单量变了会怎样」那张小表已经按仿真的结果放慢了；自己改订单量时，请把人工速度也一起改。", False),
        ("4. 一行要 60 件以上的整箱订单不算在内；打包、收货、退货也不算，两种仓都一样。", False),
        ("5. 回本年限没有算贷款利息和涨价。5 年以内算值得买；超过设备寿命（8 年，假设）算不建议买。", False),
        ("几个不好懂的数", True),
        ("忙日倍数：忙的那天要赶在收工前拣完，每小时要拣的行数是平均每小时的几倍。没有订单明细时先用表里的数。", False),
        ("旺季是平均的几倍：旺季时每天出多少件，除以全年平均每天出多少件。用来算旺季要多放几箱货。", False),
        ("每种商品平均多占几个箱位：最后一箱常常装不满，所以每种商品平均会多占大半个箱位。", False),
        ("公式和仿真的比例、机器人最多排到几成满：用仿真核对出来的，一般不用改。", False)]
    for i, (t, b) in enumerate(help_lines):
        _w(help_, f"A{1 + i}", t, b, 12 if b else 10, wrap=True)
    help_.column_dimensions["A"].width = 100

    for ws, widths in ((main, dict(A=30, B=14, C=14, D=3, E=26, F=14, G=14, H=15, I=12, J=18)), (more, dict(A=38, B=13, C=16, D=9, E=52)),
                       (calc, {"A": 38, "B": 10, **{c: 14 for c in cols}}), (src, dict(A=34, B=60, C=60, D=16, E=8, F=16, G=60))):
        for c, w in widths.items():
            ws.column_dimensions[c].width = w
        ws.sheet_view.showGridLines = False
    calc.freeze_panes, more.freeze_panes, src.freeze_panes = f"C{FIRST_ROW}", "A5", "A4"
    for ws in book:
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr = openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)
    main.page_setup.fitToHeight = 1
    book.where, book.rows = where, rows          # for tests
    return book


def cells(book_path: Path) -> tuple[dict, dict]:
    """Find input cells and result rows again from the saved file, by their names."""
    book = openpyxl.load_workbook(book_path)
    names = {**{k: v[0] for k, v in DATA_INPUTS.items()}, **{k: q["zh"] for k, q in load_param_table().items()}}
    back = {v: k for k, v in names.items()}
    where = {}
    for sheet in (MAIN, MORE):
        for row in book[sheet].iter_rows(min_row=5, max_col=2):
            if row[0].value in back and row[1].fill.fgColor.rgb == "00FFF6D6":
                where[back[row[0].value]] = (sheet, row[1].coordinate)
    rows = {}
    spec = [(k, zh) for k, zh, _, _ in ROWS]
    r = FIRST_ROW
    for k, zh in spec:
        if book[CALC][f"A{r}"].value != zh:
            raise ValueError(f"row {r} of {CALC} is not {zh}")
        if k != "#":
            rows[k] = r
        r += 1
    return where, rows


def save(book, path: Path) -> None:
    """Save, then store the value of every formula beside it, so that previews that cannot calculate show numbers too."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    book.properties.creator, book.properties.title = "Wenjie Luo", "料箱机器人仓测算表"
    book.save(buf)
    calc = Workbook(book)
    value = {}
    for sheet, cell in formula_cells(book):
        value[sheet, cell] = calc.get(sheet, cell)
    files = {f"xl/worksheets/sheet{i + 1}.xml": ws.title for i, ws in enumerate(book.worksheets)}
    with zipfile.ZipFile(buf) as z, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename in files:
                sheet, text = files[info.filename], data.decode("utf-8")

                def put(m, sheet=sheet):
                    v = value[sheet, m[1]]
                    attrs = re.sub(r'\s+t="\w+"', "", m[2])
                    if isinstance(v, str):
                        return f'<c r="{m[1]}"{attrs} t="str"><f>{m[3]}</f><v>{escape(v)}</v></c>'
                    return f'<c r="{m[1]}"{attrs}><f>{m[3]}</f><v>{float(v)!r}</v></c>'
                data = re.sub(r'<c r="([A-Z]+\d+)"([^>]*)><f>(.*?)</f><v\s*/?>(?:</v>)?</c>', put, text).encode("utf-8")
            if info.filename == "docProps/core.xml":                                    # same bytes every time
                data = re.sub(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", b"2026-12-24T00:00:00Z", data)
            item = zipfile.ZipInfo(info.filename, date_time=(2026, 12, 24, 0, 0, 0))
            item.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(item, data)
