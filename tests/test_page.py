import json
import random
import re
import shutil
import subprocess

import pytest

from toteplan import outputs, sheet_spec
from toteplan.common import ROOT, read_json

HTML = outputs.PAGE.read_text(encoding="utf-8") if outputs.PAGE.exists() else ""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_page_works_out_the_same_as_python():
    base, rng = outputs.tool_inputs(), random.Random(123)
    cases = [base] + [outputs.random_inputs(base, rng) for _ in range(40)]
    for x, got in zip(cases, outputs.node_results(cases)):
        assert outputs.worst_gap(got, outputs.python_result(x)) < 1e-9, x


def test_page_is_one_file_that_works_offline():
    assert not re.search(r"<(script|link|img|iframe)[^>]+(src|href)=", HTML)
    assert not re.search(r"\b(fetch|XMLHttpRequest|import)\s*\(|@import|url\(", HTML)
    assert len(HTML) < 600_000


def test_page_was_built_from_the_current_results():
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', HTML, re.S)[1])
    assert data == json.loads(json.dumps(outputs.page_data(), ensure_ascii=False))
    assert outputs.page_script() in HTML
    assert outputs.page_html() == HTML, "build the page again: python scripts/run_all.py --only page"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_page_writes_numbers_the_way_the_documents_do():
    """The small functions that turn results into words, taken out of the page and run on their own."""
    lines = [ln for ln in HTML.splitlines() if re.match(r"const (n0|n1|pct|money|rmb|years|verdict) = ", ln)]
    assert len(lines) == 7
    ask = "[money(534825), money(-1980), rmb(534825), years(22.24), years(null), years(101), pct(0.953177), pct(1)," \
          "...[5, 5.01, 8, 8.01, null].map((v) => verdict(v, 8)[0])]"
    done = subprocess.run([shutil.which("node"), "-e", "const D = {fx: 9.1};\n" + "\n".join(lines) + f"\nconsole.log(JSON.stringify({ask}))"],
                          capture_output=True, text=True, encoding="utf-8", check=True)
    assert json.loads(done.stdout) == ["53.5 万英镑", "−0.2 万英镑", "约 487 万元人民币", "22.2 年", "回不了本", "100 年以上", "95.3%", "100%",
                                       "值得买", "看条件", "看条件", "不建议买", "不建议买"]
    for hours, shifts, each in re.findall(r'班（(\d+) 小时）", (\d), (\d+)\]', HTML):
        assert int(hours) == int(shifts) * int(each)


def test_formulas_are_written_once():
    seen = set(sheet_spec.DATA_INPUTS) | set(outputs.load_param_table())
    for key, _, _, f in sheet_spec.ROWS:
        if key != "#":
            assert set(sheet_spec.names(f)) <= seen, key
            seen.add(key)


def test_recorded_check():
    r = read_json(ROOT / "results" / "page_check.json")
    assert r["cases"] > 300 and r["largest_difference"] < 1e-9


def test_replay_matches_the_plan():
    film, plan = read_json(ROOT / "results" / "film.json"), read_json(ROOT / "results" / "plans.json")["recommended"]
    assert len(film["robots"]) == plan["robots"]
    lay = film["layout"]
    for r in film["robots"]:
        t = [q[0] for q in r["path"]]
        assert t == sorted(t) and all(-1 <= q[1] <= lay["front"] + 1 and -4 < q[2] <= lay["rack_length"] for q in r["path"])
    done = [q[1] for q in film["series"]]
    assert done == sorted(done) and film["done_in_hour"] == done[-1] - done[0]
    row = next(q for q in plan["day_rows"] if q[0] == film["day"])
    assert row[3], "the filmed day was finished in time"
