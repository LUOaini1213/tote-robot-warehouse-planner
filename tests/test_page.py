import json
import random
import re
import shutil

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
        assert t == sorted(t) and all(-1 <= q[1] <= lay["front"] + 1 and -4 <= q[2] <= lay["rack_length"] for q in r["path"])
    done = [q[1] for q in film["series"]]
    assert done == sorted(done) and film["done_in_hour"] == done[-1] - done[0]
    row = next(q for q in plan["day_rows"] if q[0] == film["day"])
    assert row[3], "the filmed day was finished in time"
