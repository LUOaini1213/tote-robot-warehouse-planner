import ezdxf
import pytest
from ezdxf import bbox
from shapely.geometry import box as rect

from toteplan import drawing, layout, outputs
from toteplan.common import ROOT, load_params, read_json


@pytest.fixture(scope="module")
def doc():
    return ezdxf.readfile(outputs.DXF)


@pytest.fixture(scope="module")
def plan():
    return outputs.recommended_layout()


def shapes(doc, name):
    """Outer rectangles of all inserts of one block, in metres."""
    out = []
    for e in doc.modelspace().query(f"INSERT[name=='{name}']"):
        layer = {"RACK_BAY": "RACK", "ROBOT": "ROBOT", "CHARGER": "CHARGER"}.get(name, "STATION")
        b = bbox.extents([v for v in e.virtual_entities() if v.dxf.layer == layer and v.dxftype() == "LWPOLYLINE"])
        out.append(rect(b.extmin.x / 1000, b.extmin.y / 1000, b.extmax.x / 1000, b.extmax.y / 1000))
    return out


def test_drawing_holds_what_the_plan_says(doc, plan):
    s, lay = plan
    n = drawing.count(doc)
    assert n == {"rack_bays": 2 * lay["aisles"] * lay["bays"], "stations": s["stations"], "refill_stations": 1, "chargers": s["chargers"],
                 "robots": s["robots"]}
    totes = sum(1 for e in doc.blocks.get("RACK_BAY") if e.dxf.layer == "TOTE")
    assert n["rack_bays"] * totes * lay["levels"] == lay["positions"] == steps_positions()
    r = read_json(ROOT / "results" / "drawing.json")
    assert r["planned"] == r["drawn"] == n


def steps_positions():
    return read_json(ROOT / "results" / "plans.json")["recommended"]["layout"]["positions"]


def test_drawing_in_the_repository_is_the_one_the_code_builds(doc, plan):
    s, lay = plan
    fresh = drawing.build(lay, s["robots"], outputs.drawing_info(s, lay))
    key = lambda e: (e.dxf.name, round(e.dxf.insert.x), round(e.dxf.insert.y))  # noqa: E731
    assert sorted(map(key, fresh.modelspace().query("INSERT"))) == sorted(map(key, doc.modelspace().query("INSERT")))
    words = lambda d: sorted(t.dxf.text for t in d.layouts.get("Layout1").query("TEXT"))  # noqa: E731
    assert words(fresh) == words(doc) and str(lay["positions"]) in words(doc)


def test_nothing_overlaps_and_everything_is_inside(doc, plan):
    _, lay = plan
    hall = rect(0, -layout.FRONT_LANE - layout.STATION_DEPTH, lay["hall_w"], lay["rack_length"] + layout.REAR_MARGIN)
    fixed = [(k, g) for k in ("RACK_BAY", "STATION", "REFILL_STATION", "CHARGER") for g in shapes(doc, k)]
    for i, (k, a) in enumerate(fixed):
        assert hall.buffer(1e-6).contains(a), k
        for q, b in fixed[i + 1:]:
            assert a.intersection(b).area < 1e-6, (k, q)
    for r in shapes(doc, "ROBOT"):
        assert hall.contains(r)
        assert all(r.intersection(g).area < 1e-6 for k, g in fixed if k == "RACK_BAY")


def test_aisles_are_as_wide_as_the_robot_needs(doc, plan):
    _, lay = plan
    x = sorted({(round(g.bounds[0], 4), round(g.bounds[2], 4)) for g in shapes(doc, "RACK_BAY")})
    gaps = [round(b[0] - a[1], 4) for a, b in zip(x, x[1:])]
    assert gaps == [1.1, 0.1] * (lay["aisles"] - 1) + [1.1]
    assert load_params()["aisle_robot"] > drawing.ROBOT_WID


def test_dimension_texts_match_the_geometry(doc, plan):
    _, lay = plan
    values = [round(d.get_measurement()) for d in doc.modelspace().query("DIMENSION")]
    for metres in (lay["hall_w"], lay["hall_d"], lay["rack_length"], lay["aisle_pitch"], 1.1, layout.FRONT_LANE, layout.STATION_DEPTH, 0.42, 3.66):
        assert round(metres * 1000) in values, metres


def test_file_is_clean_and_the_sheet_is_to_scale(doc, plan):
    import pymupdf
    assert not doc.audit().errors
    _, lay = plan
    vp = [v for v in doc.layouts.get("Layout1").viewports() if v.dxf.status > 1]
    assert sorted(round(v.dxf.view_height / v.dxf.height) for v in vp) == [50, 100]
    with pymupdf.open(outputs.PDF) as d:
        page = d[0]
        assert (round(page.rect.width / 72 * 25.4), round(page.rect.height / 72 * 25.4)) == (594, 420)
        # the outer wall of the hall, measured on the paper, is the real width at 1:100
        widths = [r["rect"].width / 72 * 25.4 for r in page.get_drawings()]
        assert any(abs(w - lay["hall_w"] * 10) < 0.6 for w in widths)
