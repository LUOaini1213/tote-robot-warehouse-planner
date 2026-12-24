"""Do the tests notice when the code is wrong?  Break one line at a time in a copy of the repository,
run the tests that should care, and write down whether they fail (results/mutations.json).

    python scripts/mutation_test.py            all of them (a few minutes)
    python scripts/mutation_test.py --only 3 7
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from toteplan.common import RESULTS, write_json  # noqa: E402

T = "toteplan/"
# (what is broken, file, old text, new text, tests)
MUTATIONS = [
    ("粗算：忙日倍数漏乘", T + "planner.py", 'r["flow"] = x["lines_day"] * r["peak"] / r["hours"]', 'r["flow"] = x["lines_day"] / r["hours"]', "test_planner.py"),
    ("粗算：升降只算一半", T + "planner.py", '"t_lift": 4 * n', '"t_lift": 2 * n', "test_planner.py"),
    ("粗算：充电占的时间漏掉", T + "planner.py", '(r["rate"] * x["uptime"] * (1 - r["charge_loss"]))', '(r["rate"] * x["uptime"])', "test_planner.py"),
    ("人工成本：带薪假漏掉", T + "planner.py", '(52 - p["holiday_weeks"])', "52", "test_planner.py"),
    ("算账：软件服务费漏掉", T + "planner.py", ' + x["soft_fee"] * x["price_software"]', "", "test_planner.py"),
    ("算账：省不下钱也给出回本年限", T + "planner.py", 'if r["saving"] > 0 else math.inf', 'if r["saving"] else math.inf', "test_planner.py"),
    ("布局：一条巷道只算一侧货架", T + "layout.py", "per_bay = 2 * PER_BAY * levels                      # both", "per_bay = PER_BAY * levels                      # both", "test_planner.py"),
    ("布局：占地漏算货架后面的通道", T + "layout.py", "depth = length + REAR_MARGIN + FRONT_LANE", "depth = length + FRONT_LANE", "test_planner.py"),
    ("订单：正好 60 件的行没有划到整箱区", T + "demand.py", "bulk = ln.qty >= units_tote", "bulk = ln.qty > units_tote", "test_demand.py"),
    ("订单：18 点后的订单算在当天", T + "demand.py", "    k = k + late ", "    k = k + 0 * late ", "test_demand.py"),
    ("存货：偷看当月的销量", T + "demand.py", "    recent = _range(w, a, day)", "    recent = _range(w, a, day + 1)", "test_demand.py"),
    ("订单：出货箱超过 60 件", T + "demand.py", "if o != last or q > room:", "if o != last or room <= 0:", "test_demand.py"),
    ("仿真：两台机器人能进同一条巷道", T + "simulate.py", "simpy.Resource(env, 1) for _ in range(lay", "simpy.Resource(env, 2) for _ in range(lay", "test_simulate.py"),
    ("仿真：同一个料箱不能给两单一起用", T + "simulate.py", "r = s.pending.get(sku[j])", "r = None", "test_simulate.py"),
    ("仿真：机器人不用充电", T + "simulate.py", "LOW, HIGH = 0.15, 0.80", "LOW, HIGH = -99.0, 0.80", "test_simulate.py"),
    ("仿真：闲着的机器人占住充电桩，没电的等不到", T + "simulate.py", "self.chargers.capacity and not self.chargers.queue:", "self.chargers.capacity:", "test_simulate.py"),
    ("仿真：放回的料箱少记一个", T + "simulate.py", "                            self.places(sku).append(slot)\n", "                            self.places(sku).append(slot) if slot % 50 else None\n", "test_simulate.py"),
    ("仿真：达标只看最后一箱是不是当天做完", T + "simulate.py", '"ok": bool(finish[early].max(initial=0.0) <= close)', '"ok": bool(finish[early].max(initial=0.0) <= close + 6 * 3600)', "test_simulate.py"),
    ("仿真：升降时间漏掉", T + "runs.py", "storage.Rack(lay, 2 * np.abs", "storage.Rack(lay, 0 * np.abs", "test_storage.py"),
    ("人工仓：走路少算回头路", T + "manual.py", "inside = (len(seen) - 1) * length + 2 * (far", "inside = (len(seen) - 1) * length + (far", "test_manual.py"),
    ("人工仓：不凑满一车就走", T + "manual.py", "env.now if len(self.queue) >= cart else", "env.now if len(self.queue) >= 1 else", "test_manual.py"),
    ("货位：热销商品放到最远处", T + "storage.py", "(rng.random(len(sku)), -weight)", "(rng.random(len(sku)), weight)", "test_storage.py"),
    ("统计：达标率除错分母", T + "runs.py", '"pass_rate": 1 - len(fail) / n_days', '"pass_rate": 1 - len(fail) / len(rows)', "test_simulate.py"),
    ("加单量：拿当天的订单重复一遍", T + "runs.py", "if q != d and lines[q] > 0]", "if lines[q] > 0]", "test_simulate.py"),
    ("自检：排队公式写错", T + "selfcheck.py", "rho * mean * (1 + cv2) / (2 * (1 - rho))", "rho * mean * (1 + cv2) / (1 - rho)", "test_simulate.py"),
    ("敏感性：反推的数不对", T + "cost.py", 'return r["saving"] * years - r["invest"]', 'return r["saving"] * years - 0.9 * r["invest"]', "test_cost.py"),
    ("Excel 和网页：补货漏乘忙日倍数", T + "sheet_spec.py", "{flow}/{hits}+{refills_day}*{peak}/{hours}", "{flow}/{hits}+{refills_day}/{hours}", "test_excel.py test_page.py"),
    ("Excel：值不值得买的分界写错", T + "excel.py", 'IF({pb}<=5,"值得买"', 'IF({pb}<=6,"值得买"', "test_excel.py"),
    ("公式核对程序：向上取整变成向下", T + "xlcalc.py", "math.ceil(abs(v) * k)", "math.floor(abs(v) * k)", "test_excel.py"),
    ("图纸：少画一排货架", T + "drawing.py", 'for b in range(lay["bays"]):\n            y = b * BAY_W', 'for b in range(lay["bays"] - 1):\n            y = b * BAY_W', "test_drawing.py"),
    ("图纸：数量表写死", T + "outputs.py", '("料箱位（个）", str(lay["positions"]))', '("料箱位（个）", "6000")', "test_drawing.py"),
    ("说明：百分数取错", T + "facts.py", "half_up(v * 100, d)", "half_up(v * 101, d)", "test_texts.py"),
    # added in review: places where nothing turned red at first
    ('仿真：机器人从不送修', T + "runs.py", 'rng.binomial(robots, 1 - p["uptime"])', 'rng.binomial(robots, 0.0)', 'test_storage.py'),
    ('订单：忙日速度不给最后一箱留时间', T + "demand.py", 'LEAD_H = 1 / 3', 'LEAD_H = 0.0', 'test_demand.py'),
    ('算账：夜班加价漏算', T + "planner.py", 'night = 1 + x["night_extra"] * (x["shifts"] - 1) / x["shifts"]', 'night = 1', 'test_excel.py'),
    ('算账：人工仓的租金按机器人仓的面积算', T + "planner.py", 'r["manual_area"] * x["rent"]', 'r["area"] * x["rent"]', 'test_excel.py'),
    ('仿真：补货时间减半', T + "simulate.py", 'base = p["t_refill"]', 'base = 0.5 * p["t_refill"]', 'test_simulate.py'),
    ('选方案：达标线偷偷降到 90%', T + "steps.py", 'PASS, PASS_BASIC, GROWTH = 0.95', 'PASS, PASS_BASIC, GROWTH = 0.90', 'test_results.py'),
    ('选方案：达标的里面选了最贵的', T + "steps.py", 'return min((t for t in table', 'return max((t for t in table', 'test_results.py'),
    ('算账：单量变大，人工速度却不变', T + "steps.py", '"manual_rate": x["manual_rate"] * rate}', '"manual_rate": x["manual_rate"]}', 'test_excel.py'),
    ('敏感性：8 年内回本数成 5 年内', T + "cost.py", '(pay <= x["life"]).mean()', '(pay <= 5).mean()', 'test_cost.py'),
    ('网页：万英镑少除了十倍', "templates/page.html", 'n1(Math.abs(v) / 1e4) + " 万英镑"', 'n1(Math.abs(v) / 1e3) + " 万英镑"', 'test_page.py'),
    ('网页：值得买的线从 5 年改成 7 年', "templates/page.html", 'v <= 5 ? ["值得买"', 'v <= 7 ? ["值得买"', 'test_page.py'),
    ('网页：两班按钮按 20 小时算', "templates/page.html", '["两班（16 小时）", 2, 8]', '["两班（16 小时）", 2, 10]', 'test_page.py'),
    ('回放：在走和在取放弄反', T + "replay.py", '"move": 1, "handle": 2', '"move": 2, "handle": 1', 'test_simulate.py'),
    ('缓存：改了参数还用旧结果', T + "jobs.py", 'hashlib.sha256((ROOT / "config" / "params.json").read_bytes())', 'hashlib.sha256()', 'test_data.py'),
    ('清洗：取消的订单没有去掉', "scripts/fetch_data.py", 'if inv.startswith("C"):', 'if inv.startswith("X"):', 'test_data.py'),
    ('人工仓：16 点以后还在等凑满车', T + "manual.py", 'min(max(t[self.queue[0]] + wait, env.now), max(late, env.now))', 'max(t[self.queue[0]] + wait, env.now)', 'test_manual.py'),
    ('粗算：两班不多备充电桩', T + "planner.py", '+ int(shifts) - 1', '', 'test_planner.py'),
]


def count_tests() -> None:
    listed = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts=", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", errors="replace").stdout
    write_json(RESULTS / "tests.json", {"tests": sum("::" in ln for ln in listed.splitlines())})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", type=int)
    ap.add_argument("--count", action="store_true", help="only count the tests (results/tests.json)")
    a = ap.parse_args()
    if a.count:
        count_tests()
        return 0
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "_tmp", "raw", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "OMP_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"}

        def run(tests):
            files = [f"tests/{t}" for t in tests.split()]
            return subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *files], cwd=copy, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace")
        first = run("")
        if first.returncode != 0:
            raise SystemExit("the tests already fail before anything is broken\n" + first.stdout[-2000:])
        for i, (what, file, old, new, tests) in enumerate(MUTATIONS, 1):
            if a.only and i not in a.only:
                continue
            path = copy / file
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                raise SystemExit(f"{i}. {what}: found {text.count(old)} times in {file}")
            path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
            done = run(tests)
            path.write_text(text, encoding="utf-8", newline="\n")
            caught = done.returncode == 1
            failed = next((ln.split(" - ")[0].replace("FAILED ", "") for ln in done.stdout.splitlines() if ln.startswith("FAILED")), "")
            if done.returncode not in (0, 1):
                raise SystemExit(f"{i}. {what}: pytest stopped with {done.returncode}\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
            print(f"{i:2d} {'caught ' if caught else 'MISSED '} {what}  {failed}", flush=True)
            out.append({"no": i, "what": what, "file": file, "caught": caught, "by": failed})
    if not a.only:
        write_json(RESULTS / "mutations.json", {"broken": len(out), "caught": sum(r["caught"] for r in out), "list": out})
        count_tests()
    print(json.dumps({"broken": len(out), "caught": sum(r["caught"] for r in out)}))
    return 0 if all(r["caught"] for r in out) else 1


if __name__ == "__main__":
    sys.exit(main())
