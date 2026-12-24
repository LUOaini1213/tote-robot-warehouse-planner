"""Every number in the README and the documents comes from results/, and the printed files show the same."""
import re
import unicodedata
from collections import Counter
from html import unescape

import pytest

from toteplan import facts, outputs
from toteplan.common import ROOT, read_json

PDFS = {"proposal_zh": 2, "proposal_en": 2, "sales_sheet_zh": 1, "market_note_zh": 1}


def test_texts_are_the_ones_the_program_writes():
    for path, text in outputs.text_files().items():
        assert (ROOT / path).read_text(encoding="utf-8") == text, f"{path} is not up to date: run scripts/run_all.py --only texts"


# numbers that may stand in a template: rules fixed in advance, dates, paper sizes, names, and public facts that carry a source
ALLOWED = {
    "README.md": {"0", "1", "2", "3", "4", "5", "8", "10", "15", "16", "16:00", "18", "18:00", "30", "60", "80", "95", "120", "200", "350", "2012", "4.0", "20", "2009", "2011", "2026"},
    "proposal_zh.html": {"0", "1", "2", "3", "5", "15", "16", "18", "60", "95", "2026", "12", "24", "4.0"},
    "proposal_en.html": {"4.0", "0", "1", "2", "3", "4", "5", "6", "7", "15:00", "16:00", "18:00", "60", "95", "2026", "12", "24"},
    "sales_sheet_zh.html": {"3", "600", "400", "300", "60", "95", "2026", "12", "24"},
    "market_note_zh.html": {"1", "2", "3", "4", "5", "6", "8.21", "12.71", "13.21", "29.8", "11.6", "88", "9.7", "11.7", "24.18", "60", "11", "12", "85", "24", "2011", "2019", "2021",
                            "2024", "2025", "2026", "2027"},
}


@pytest.mark.parametrize("name", outputs.TEXTS)
def test_no_result_is_typed_by_hand(name):
    t = (ROOT / "templates" / name).read_text(encoding="utf-8")
    t = re.sub(r"\{\{\w+\}\}|/\*DOC_CSS\*/|（S\d\d）", " ", t)
    t = re.sub(r"<style>.*?</style>|<[^>]+>|```.*?```|`[^`]*`|\]\([^)]*\)", " ", t, flags=re.S)
    found = set(re.findall(r"\d[\d,]*(?:\.\d+)?(?::\d\d)?", t))
    assert found <= ALLOWED[name], sorted(found - ALLOWED[name])


def test_public_numbers_in_the_market_note_are_in_the_source_table():
    src = facts.sources()
    text = (ROOT / "templates" / "market_note_zh.html").read_text(encoding="utf-8")
    for number, i in {"29.8": "M01", "11.6": "M02", "88%": "M05", "9.7": "M03", "11.7": "M03", "24.18": "S13", "85 万元": "S04", "8.21": "M06", "13.21": "M06"}.items():
        assert number in text and number in src[i]["value_used"] + src[i]["quote_or_place"], (number, i)


def test_readme_opens_with_three_sentences_and_ends_in_english():
    lines = outputs.text_files()["README.md"].split("\n")
    assert lines[0].startswith("# ") and all(re.search(r"[一-鿿]", q) for q in lines[2:5]) and lines[5] == ""
    body = "\n".join(lines)
    assert body.index("## 结论") < body.index("## English summary") and not re.search(r"[→⇒]", body)


def test_public_comparisons_in_the_readme_name_their_source():
    text, src = (ROOT / "templates" / "README.md").read_text(encoding="utf-8"), facts.sources()
    assert "80 到 120 行（S08）" in text and "80–120" in src["S08"]["value_used"]
    assert "200 到 350 次（S09）" in text and "200–350" in src["S09"]["value_used"]


def test_links_point_to_files_that_exist():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    links = [q for q in re.findall(r"\]\(([^)#]+)\)", text) if not q.startswith("http")]
    assert len(links) > 10
    for q in links:
        assert (ROOT / q).exists(), q


@pytest.mark.parametrize("name,pages", PDFS.items())
def test_printed_documents(name, pages):
    import pymupdf
    f = facts.facts()
    with pymupdf.open(ROOT / "docs" / f"{name}.pdf") as d:
        assert len(d) == pages
        text = re.sub(r"\s+", "", "".join(p.get_text() for p in d))
    keys = {"proposal_zh": ("r_invest", "r_saving", "payback", "r_pass1", "r_pass2", "g_robots", "m_rate"),
            "proposal_en": ("r_invest_k", "saving_k", "payback", "r_pass1", "r_pass2", "g_robots", "m_rate"),
            "sales_sheet_zh": ("day_mean", "m_rate", "payback", "one_less", "rent_limit"), "market_note_zh": ("need_wage_life", "rent_limit", "payback")}[name]
    for k in keys:
        assert f[k].replace(" ", "") in text, k
    # the PDF is a print of the current HTML: the same letters, digits and characters, whatever their order on the page
    html = (ROOT / "docs" / "src" / f"{name}.html").read_text(encoding="utf-8")
    words = re.sub(r"<style>.*?</style>|<title>.*?</title>|<[^>]+>", " ", html, flags=re.S)
    listed = "".join(str(i + 1) for q in re.findall(r"<ol.*?</ol>", html, re.S) for i in range(q.count("<li>")))      # the printer adds these
    signs = lambda s: Counter(c for c in unicodedata.normalize("NFKC", unescape(s)) if c.isalnum())  # noqa: E731
    assert signs(words + listed) == signs(text), "print the documents again: node scripts/render.cjs docs"


def test_counts_of_tests_and_breakages_are_true(request):
    r, n = read_json(ROOT / "results" / "mutations.json"), read_json(ROOT / "results" / "tests.json")["tests"]
    assert r["broken"] == r["caught"] == len(r["list"]) >= 12
    collected = request.session.testscollected
    if collected > n - 5:                                             # the whole suite is running
        assert collected == n, "count again: python scripts/mutation_test.py --count"
    assert f"故意改坏 {r['broken']} 处代码 | {r['caught']} 处被测试发现，共 {n} 个测试" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_facts_are_plain():
    assert [facts.pct(0.9532), facts.pct(0.5, 0), facts.wan(534825), facts.kilo(534825), facts.clock(18.43), facts.clock(26.0), facts.years(None)] == [
        "95.3%", "50%", "53.5", "535", "18:26", "26:00", "回不了本"]
