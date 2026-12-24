import random

import openpyxl
import pytest

from toteplan import excel, outputs, xlcalc
from toteplan.common import read_json, ROOT
from toteplan.planner import evaluate
from toteplan.sheet_spec import ROWS


@pytest.fixture(scope="module")
def cases():
    base, rng = outputs.tool_inputs(), random.Random(99)
    return [base] + [outputs.random_inputs(base, rng) for _ in range(40)]


def test_sheet_works_out_the_same_as_python(cases):
    for x, got in zip(cases, outputs.sheet_results(outputs.XLSX, cases)):
        assert outputs.worst_gap(got, outputs.python_result(x)) < 1e-9, x


def test_sheet_arrives_at_the_recommended_plan(cases):
    plan = read_json(ROOT / "results" / "plans.json")["recommended"]
    r = outputs.python_result(cases[0])
    assert [r[k] for k in ("aisles", "stations", "robots", "chargers", "positions")] == [
        plan["aisles"], plan["stations"], plan["robots"], plan["chargers"], plan["layout"]["positions"]]
    assert r["payback"] == pytest.approx(read_json(ROOT / "results" / "cost.json")["plans"]["recommended"]["payback"], rel=1e-5)


def test_random_customers_are_not_all_alike(cases):
    r = [outputs.python_result(x) for x in cases]
    assert len({q["robots"] for q in r}) > 8 and any(q["payback"] < 8 for q in r) and any(q["payback"] == float("inf") for q in r)


def test_verdict_cell_uses_the_same_lines(cases):
    from toteplan.planner import verdict
    where, _ = excel.cells(outputs.XLSX)
    wb, seen = xlcalc.Workbook(openpyxl.load_workbook(outputs.XLSX)), set()
    cheap = {**cases[0], "price_robot": 17000, "manual_rate": 45, "robots_set": 3, "wage": 18}
    for x in [*cases, cheap, {**cheap, "robots_set": 6, "manual_rate": 60}, {**cheap, "robots_set": 8, "manual_rate": 60}, {**cheap, "robots_set": 8}]:
        for k, v in x.items():
            wb.set(*where[k], v)
        want = verdict(outputs.python_result(x)["payback"], x["life"])
        assert wb.get(excel.MAIN, "F5") == want
        seen.add(want)
    assert len(seen) == 3


def test_workbook_in_the_repository_is_the_one_the_code_builds():
    fresh, saved = outputs.workbook(), openpyxl.load_workbook(outputs.XLSX)
    assert fresh.sheetnames == saved.sheetnames
    for ws in fresh:
        for row in ws.iter_rows():
            for c in row:
                v = saved[ws.title][c.coordinate].value
                want = None if c.value == "" else c.value
                assert v == (pytest.approx(want) if isinstance(want, float) else want), (ws.title, c.coordinate)


def test_results_are_formulas_not_pasted_numbers():
    book = openpyxl.load_workbook(outputs.XLSX)
    calc = book[excel.CALC]
    _, rows = excel.cells(outputs.XLSX)
    assert len(rows) == sum(1 for r in ROWS if r[0] != "#")
    for r in rows.values():
        for c in "CDEFG":
            assert str(calc[f"{c}{r}"].value).startswith("="), (c, r)
    for cell in ("F5", "F6", "F13", "B21", "C21", "H18", "I21"):
        assert str(book[excel.MAIN][cell].value).startswith("="), cell


def test_stored_values_are_what_the_formulas_give():
    book, shown = openpyxl.load_workbook(outputs.XLSX), openpyxl.load_workbook(outputs.XLSX, data_only=True)
    calc = xlcalc.Workbook(book)
    cells = xlcalc.formula_cells(book)
    assert len(cells) > 250
    for sheet, cell in cells:
        v, w = calc.get(sheet, cell), shown[sheet][cell].value
        assert v == w if isinstance(v, str) else w == pytest.approx(v, rel=1e-9), (sheet, cell)


def test_volume_columns_use_the_picking_rate_of_that_volume():
    """The small table 'what if the volume changes' has to say what planner.py says for that volume and that picking rate."""
    from toteplan import steps
    book = openpyxl.load_workbook(outputs.XLSX, data_only=True)
    calc, main, (_, rows) = book[excel.CALC], book[excel.MAIN], excel.cells(outputs.XLSX)
    x, rate = steps.inputs(), {}
    for c, k in zip("CDEFG", excel.VOLUMES):
        want = evaluate(steps.at_volume(x, k))
        for key in ("robots", "invest", "saving", "payback", "manual_h"):
            assert calc[f"{c}{rows[key]}"].value == pytest.approx(want[key], rel=1e-5), (k, key)
        rate[k] = calc[f"{c}{excel.HEAD['manual_rate']}"].value
    assert rate[1] > rate[1.5] > rate[2] > rate[3]                          # a bigger building means more walking
    assert [main[f"J{17 + i}"].value for i in range(5)] == [rate[k] for k in sorted(rate)]


def test_changing_the_three_main_inputs_changes_the_answer():
    base = outputs.tool_inputs()
    a, b, c, d = outputs.sheet_results(outputs.XLSX, [base, {**base, "lines_day": base["lines_day"] * 3}, {**base, "shifts": 2, "hours_shift": 8}, {**base, "wage": 25}])
    assert b["robots"] > a["robots"] > c["robots"]
    assert d["payback"] < a["payback"] and d["robots"] == a["robots"]


def test_calculator_on_hand_made_formulas():
    book = openpyxl.Workbook()
    ws = book.active
    ws["A1"], ws["A2"], ws["A3"] = 3, 4, "=SQRT(A1*A1+A2*A2)"
    ws["B1"], ws["B2"] = "=IF(A3>4.5,MAX(A1:A2)-1,1/0)", '=IF(A3=0,1/0,"ok")'
    ws["B3"], ws["B4"], ws["B5"] = "=ROUNDUP(2.1,0)*2^3-INT(7.9)", "=-SUM(A1:A3)/2", "=ROUNDUP(5-1E-9,0)"
    c = xlcalc.Workbook(book)
    t = ws.title
    assert [c.get(t, k) for k in ("A3", "B1", "B2", "B3", "B4", "B5")] == [5, 3, "ok", 17, -6, 5]


def test_recorded_check():
    r = read_json(ROOT / "results" / "excel_check.json")
    assert r["cases"] > 300 and r["largest_difference"] < 1e-9
    real = r["spreadsheet_program"]                                   # opened and calculated by Excel itself, this very file
    assert real["sha256"] == outputs.book_hash(outputs.XLSX) and real["cases"] >= 20 and real["largest_difference"] < 1e-9
