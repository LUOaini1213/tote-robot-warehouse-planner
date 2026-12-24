"""Floor plan as DXF, plus a true-to-scale PDF and a PNG preview, drawn from the chosen plan.

Model space is in millimetres, 1:1. Every rack bay, station, charger and robot is one block insert, so
the drawing can be counted. The sheet (paper space, A2) shows the plan at 1:100 and one rack bay at 1:50.
"""
from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf import units
from ezdxf.enums import TextEntityAlignment as TA

from . import layout as L

FONT = "simhei.ttf"
MM = 1000.0
LAYERS = {"RACK": 5, "TOTE": 253, "AISLE": 8, "STATION": 94, "CHARGER": 30, "ROBOT": 212, "LANE": 8, "WALL": 7, "FLOW": 1, "DIM": 252, "TEXT": 7,
          "SHEET": 7}
ROBOT_LEN, ROBOT_WID = 1.73, 0.95       # outline from the public specification table (S02)
BAY_W = L.PER_BAY * L.SLOT_W


def _doc():
    ezdxf.options.write_fixed_meta_data_for_testing = True            # no time stamps or random ids: same plan, same file
    doc = ezdxf.new("R2018", setup=True)
    doc.units = units.MM
    doc.styles.add("CN", font=FONT)
    for name, color in LAYERS.items():
        doc.layers.add(name, color=color)
    doc.header["$LTSCALE"] = 25
    doc.layers.get("AISLE").dxf.linetype = "CENTER"
    doc.layers.get("LANE").dxf.linetype = "DASHED"
    st = doc.dimstyles.add("PLAN100")
    st.dxf.dimtxsty, st.dxf.dimtxt, st.dxf.dimasz, st.dxf.dimexe, st.dxf.dimexo = "CN", 250, 180, 120, 200
    st.dxf.dimdec, st.dxf.dimtad, st.dxf.dimgap, st.dxf.dimclrt = 0, 1, 80, 7
    st.dxf.dimblk = ezdxf.ARROWS.architectural_tick
    st.dxf.dimtih = st.dxf.dimtoh = 0
    st.dxf.dimlfac = 1
    return doc


def _rect(b, x0, y0, x1, y1, layer, **kw):
    return b.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer, **kw})


def _text(b, s, x, y, h, layer="TEXT", align=TA.MIDDLE_CENTER, color=None):
    a = {"layer": layer, "style": "CN"}
    if color is not None:
        a["color"] = color
    return b.add_text(s, height=h, dxfattribs=a).set_placement((x, y), align=align)


def _blocks(doc):
    """Insertion points: rack bay = front left corner at the aisle side; stations = middle of the shelf edge."""
    d = L.RACK_DEPTH * MM
    b = doc.blocks.new("RACK_BAY")                      # runs along +y, depth along +x
    _rect(b, 0, 0, d, BAY_W * MM, "RACK")
    for k in range(L.PER_BAY):
        y = (k + 0.5) * L.SLOT_W * MM
        _rect(b, 25, y - 200, 625, y + 200, "TOTE")

    w = (L.STATION_PITCH - 0.6) * MM
    for name, label in (("STATION", "拣货台"), ("REFILL_STATION", "补货台")):
        b = doc.blocks.new(name)
        _rect(b, -1700, -700, 1700, 0, "STATION")       # buffer shelf, 24 totes on 3 levels
        for k in range(8):
            _rect(b, -1690 + k * 422, -650, -1690 + k * 422 + 400, -50, "TOTE")
        b.add_circle((0, -1350), 260, dxfattribs={"layer": "STATION"})
        if name == "STATION":
            _rect(b, -1700, -2700, 1700, -2000, "STATION")  # shelf with the open order boxes
            for k in range(8):
                _rect(b, -1690 + k * 422, -2650, -1690 + k * 422 + 400, -2050, "TOTE")
        else:
            _rect(b, -1700, -2900, 1700, -2000, "STATION")  # bench for opening cartons
        _rect(b, -w / 2, -L.STATION_DEPTH * MM + 1200, w / 2, 0, "STATION", linetype="DASHED")
        _text(b, label, 0, -3250, 320, "STATION")

    b = doc.blocks.new("CHARGER")                       # parking place with the plug at the wall side
    _rect(b, -550, -2300, 550, -300, "CHARGER", linetype="DASHED")
    _rect(b, -250, -2700, 250, -2300, "CHARGER")
    b.add_line((-60, -2420), (60, -2580), dxfattribs={"layer": "CHARGER"})

    b = doc.blocks.new("ROBOT")
    _rect(b, -ROBOT_WID / 2 * MM, -ROBOT_LEN / 2 * MM, ROBOT_WID / 2 * MM, ROBOT_LEN / 2 * MM, "ROBOT")
    b.add_circle((0, 0), 250, dxfattribs={"layer": "ROBOT"})
    _rect(b, -300, ROBOT_LEN / 2 * MM - 420, 300, ROBOT_LEN / 2 * MM - 20, "ROBOT")


def robot_parking(lay: dict, robots: int) -> list[tuple[float, float]]:
    """Where the robots stand in the drawing: first at the chargers, the others in aisle mouths, spread out."""
    at_plug = [(x, -L.FRONT_LANE - 1.3) for x in lay["charger_x"]][:robots]
    rest = robots - len(at_plug)
    a = lay["aisles"]
    return at_plug + [(lay["aisle_x"][int((i + 0.5) * a / rest)], 1.2) for i in range(rest)]


def build(lay: dict, robots: int, info: dict) -> ezdxf.document.Drawing:
    doc = _doc()
    _blocks(doc)
    m = doc.modelspace()
    ox = L.SIDE_MARGIN                                   # x of the first rack inside the hall
    X = lambda v: (v + ox) * MM                          # noqa: E731
    Y = lambda v: v * MM                                 # noqa: E731
    pitch, a_w = lay["aisle_pitch"], lay["aisle_pitch"] - 2 * L.RACK_DEPTH - L.BACK_GAP
    length, front = lay["rack_length"], lay["front"]
    bottom = -L.FRONT_LANE - L.STATION_DEPTH
    # racks: in every aisle module a rack on the left, the aisle, a rack on the right, then the gap
    for a in range(lay["aisles"]):
        left = a * pitch + L.BACK_GAP / 2
        for b in range(lay["bays"]):
            y = b * BAY_W
            m.add_blockref("RACK_BAY", (X(left), Y(y)), dxfattribs={"layer": "RACK"})
            m.add_blockref("RACK_BAY", (X(left + L.RACK_DEPTH + a_w), Y(y)), dxfattribs={"layer": "RACK"})
        c = lay["aisle_x"][a]
        m.add_line((X(c), Y(-0.3)), (X(c), Y(length + 0.3)), dxfattribs={"layer": "AISLE"})
        _text(m, f"{a + 1:02d}", X(c), Y(length + 0.5), 350, "TEXT")
    # hall, front lane
    _rect(m, 0, Y(bottom), lay["hall_w"] * MM, Y(length + L.REAR_MARGIN), "WALL", lineweight=50)
    m.add_line((0, Y(-L.FRONT_LANE)), (lay["hall_w"] * MM, Y(-L.FRONT_LANE)), dxfattribs={"layer": "LANE"})
    _text(m, "机器人行走区（两台能错开）", X(front * 0.5), Y(-L.FRONT_LANE / 2), 350, "LANE")
    # stations and chargers
    for x in lay["refill_x"]:
        m.add_blockref("REFILL_STATION", (X(x), Y(-L.FRONT_LANE)), dxfattribs={"layer": "STATION"})
    for x in lay["station_x"]:
        m.add_blockref("STATION", (X(x), Y(-L.FRONT_LANE)), dxfattribs={"layer": "STATION"})
    for x in lay["charger_x"]:
        m.add_blockref("CHARGER", (X(x), Y(-L.FRONT_LANE)), dxfattribs={"layer": "CHARGER"})
    for x, y in robot_parking(lay, robots):
        m.add_blockref("ROBOT", (X(x), Y(y)), dxfattribs={"layer": "ROBOT"})
    # goods in and out
    middle = lambda xs: sum(xs) / len(xs)  # noqa: E731
    for x, s, up_ in ((middle(lay["refill_x"]), "补货进来（从整箱区）", True), (middle(lay["station_x"]), "出货箱去打包、出库", False)):
        y0, y1 = (bottom - 1.6, bottom + 0.2) if up_ else (bottom + 0.2, bottom - 1.6)
        m.add_line((X(x), Y(y0)), (X(x), Y(y1)), dxfattribs={"layer": "FLOW", "lineweight": 50})
        s_ = 1 if up_ else -1
        m.add_solid([(X(x) - 220, Y(y1) - s_ * 450), (X(x) + 220, Y(y1) - s_ * 450), (X(x), Y(y1))], dxfattribs={"layer": "FLOW"})
        _text(m, s, X(x) + 400, Y(bottom - 1.0), 350, "FLOW", TA.MIDDLE_LEFT)
        _rect(m, X(x) - 1500, Y(bottom) - 80, X(x) + 1500, Y(bottom) + 80, "WALL")          # door

    def dim(p1, p2, off, angle):
        m.add_linear_dim(base=off, p1=p1, p2=p2, angle=angle, dimstyle="PLAN100", dxfattribs={"layer": "DIM"}).render()
    top = Y(length + L.REAR_MARGIN)
    dim((0, top), (lay["hall_w"] * MM, top), (0, top + 1900), 0)
    dim((X(0), Y(length)), (X(pitch), Y(length)), (0, top + 900), 0)
    dim((X(pitch + L.BACK_GAP / 2 + L.RACK_DEPTH), Y(length)), (X(pitch + L.BACK_GAP / 2 + L.RACK_DEPTH + a_w), Y(length)), (0, top + 900), 0)
    right = lay["hall_w"] * MM
    for y0, y1 in ((length, length + L.REAR_MARGIN), (0, length), (-L.FRONT_LANE, 0), (bottom, -L.FRONT_LANE)):
        dim((right, Y(y0)), (right, Y(y1)), (right + 900, 0), 90)
    dim((right, Y(bottom)), (right, Y(length + L.REAR_MARGIN)), (right + 1900, 0), 90)
    _elevation(m, lay, (lay["hall_w"] + 12) * MM, 0)
    _sheet(doc, lay, robots, info)
    return doc


def _elevation(m, lay: dict, x0: float, y0: float) -> None:
    """Front view of one rack bay."""
    levels = lay["levels"]
    pitch = lay["level_pitch"] * MM
    top = (L.FIRST_LEVEL * MM) + (levels - 1) * pitch + 320
    for x in (x0 - 30, x0 + BAY_W * MM - 30):
        _rect(m, x, y0, x + 60, y0 + top + 60, "RACK")
    for k in range(levels):
        y = y0 + L.FIRST_LEVEL * MM + k * pitch
        _rect(m, x0 + 30, y - 60, x0 + BAY_W * MM - 30, y, "RACK")
        for q in range(L.PER_BAY):
            c = x0 + (q + 0.5) * L.SLOT_W * MM
            _rect(m, c - 200, y, c + 200, y + 300, "TOTE")
    m.add_line((x0 - 600, y0), (x0 + BAY_W * MM + 600, y0), dxfattribs={"layer": "WALL"})

    def dim(p1, p2, base, angle):
        d = m.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, dimstyle="PLAN100", dxfattribs={"layer": "DIM"}, override={"dimtxt": 125, "dimasz": 90, "dimexe": 60, "dimexo": 100, "dimgap": 40})
        d.render()
    first, last = y0 + L.FIRST_LEVEL * MM, y0 + L.FIRST_LEVEL * MM + (levels - 1) * pitch
    right = x0 + BAY_W * MM
    dim((right, y0), (right, first), (right + 450, 0), 90)
    dim((right, first), (right, first + pitch), (right + 450, 0), 90)
    dim((right, y0), (right, last), (right + 900, 0), 90)
    dim((x0, y0 + top), (right, y0 + top), (0, y0 + top + 450), 0)


def _sheet(doc, lay: dict, robots: int, info: dict) -> None:
    """A2 landscape, 594 x 420 mm."""
    ps = doc.layouts.get("Layout1")
    ps.page_setup(size=(594, 420), margins=(0, 0, 0, 0), units="mm")
    _rect(ps, 10, 10, 584, 410, "SHEET", lineweight=70)
    cx, cy = lay["hall_w"] * MM / 2 + 900, (lay["rack_length"] - L.FRONT_LANE - L.STATION_DEPTH) * MM / 2 + 200
    pw, ph = 400, 340
    ps.add_viewport(center=(215, 235), size=(pw, ph), view_center_point=(cx, cy), view_height=ph * info["scale"], status=2)
    ex = (lay["hall_w"] + 12) * MM + BAY_W * MM / 2 + 200
    ps.add_viewport(center=(502, 330), size=(140, 110), view_center_point=(ex, 2150), view_height=110 * 50, status=3)
    _text(ps, f"平面图 1:{info['scale']}", 215, 30, 7, "SHEET")
    _text(ps, "货架立面 1:50", 502, 268, 5, "SHEET")
    ps.add_line((430, 10), (430, 410), dxfattribs={"layer": "SHEET"})
    # quantities
    y = 250
    _text(ps, "数量表", 440, y, 6, "SHEET", TA.MIDDLE_LEFT)
    for k, (name, val) in enumerate(info["table"]):
        yy = y - 12 - k * 9
        ps.add_line((440, yy - 4.5), (576, yy - 4.5), dxfattribs={"layer": "SHEET", "color": 252})
        _text(ps, name, 440, yy, 4, "SHEET", TA.MIDDLE_LEFT)
        _text(ps, val, 576, yy, 4, "SHEET", TA.MIDDLE_RIGHT)
    y -= 12 + 9 * len(info["table"]) + 6
    _text(ps, "说明", 440, y, 6, "SHEET", TA.MIDDLE_LEFT)
    for k, s in enumerate(info["notes"]):
        _text(ps, s, 440, y - 10 - k * 7, 3.5, "SHEET", TA.MIDDLE_LEFT)
    # title block
    _rect(ps, 430, 10, 584, 62, "SHEET", lineweight=50)
    for yy in (49, 36, 23):
        ps.add_line((430, yy), (584, yy), dxfattribs={"layer": "SHEET"})
    ps.add_line((507, 10), (507, 36), dxfattribs={"layer": "SHEET"})
    _text(ps, info["title"], 507, 55.5, 5.5, "SHEET")
    _text(ps, info["subtitle"], 507, 42.5, 3.8, "SHEET")
    for (x, yy), s in zip(((434, 29.5), (511, 29.5), (434, 16.5), (511, 16.5)), info["cells"]):
        _text(ps, s, x, yy, 3.8, "SHEET", TA.MIDDLE_LEFT)


def save(doc, path: Path) -> None:
    """Write the DXF; the list of object classes gets a fixed order, so that the same plan always gives the same file."""
    doc.classes.add_required_classes(doc.dxfversion)
    doc.classes.classes = dict(sorted(doc.classes.classes.items()))
    with open(path, "w", encoding=doc.output_encoding, errors="dxfreplace", newline="\n") as f:
        doc.write(f)


def render(doc, pdf: Path, png: Path, dpi: int = 110) -> None:
    from ezdxf.addons.drawing import Frontend, RenderContext, layout, pymupdf
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration, LineweightPolicy

    ps = doc.layouts.get("Layout1")
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, lineweight_policy=LineweightPolicy.ABSOLUTE,
                        lineweight_scaling=0.6)
    out = pymupdf.PyMuPdfBackend()
    Frontend(RenderContext(doc), out, config=cfg).draw_layout(ps)
    page = layout.Page(594, 420, layout.Units.mm, margins=layout.Margins.all(10))
    data = out.get_pdf_bytes(page, settings=layout.Settings(fit_page=False, scale=1))
    import pymupdf as mu
    with mu.open(stream=data, filetype="pdf") as d:
        d[0].get_pixmap(dpi=dpi).save(png)
        d.xref_set_key(-1, "ID", "null")                              # a random number that would change the file every time
        Path(pdf).write_bytes(d.tobytes(no_new_id=True))


def count(doc) -> dict:
    """What is really in the drawing."""
    from collections import Counter

    c = Counter(e.dxf.name for e in doc.modelspace().query("INSERT"))
    return {"rack_bays": c["RACK_BAY"], "stations": c["STATION"], "refill_stations": c["REFILL_STATION"], "chargers": c["CHARGER"], "robots": c["ROBOT"]}
