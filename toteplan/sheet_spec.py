"""The formulas of the Excel sheet and the web page, written once.

Each row is (key, Chinese name, unit, formula). Formulas use Excel functions; ``{name}`` is an input or an
earlier row. ``excel()`` turns them into cell formulas, ``javascript()`` into code for the page. The Python
version in planner.py is written separately, so comparing the two really tests something.
"""
from __future__ import annotations

import re

from . import layout as L
from .planner import USUAL_PACE

UP = "ROUNDUP({}-1E-9,0)"

INPUT_GROUPS = [
    ("订单（从订单明细算出来）", ["lines_day", "days_year", "units_line", "peak_1", "peak_2", "season_ratio", "skus", "spare_per_sku"]),
    ("上班", ["shifts", "hours_shift"]),
    ("人工", ["wage", "ni_rate", "ni_from", "pension_rate", "pension_from", "holiday_weeks", "week_hours", "paid_ratio", "night_extra",
              "manual_rate"]),
    ("存货", ["units_tote", "cover_days", "fill"]),
    ("机器人", ["v", "acc", "v_lift", "t_fork", "t_hand", "carry", "run_h", "charge_h", "kw", "uptime", "care_h"]),
    ("拣货台和补货", ["t_tote", "t_line", "t_unit", "station_util", "t_refill", "t_refill_walk"]),
    ("货架和场地", ["levels", "level_pitch", "aisle_robot", "shelf_levels", "aisle_manual"]),
    ("价钱（英镑）", ["price_robot", "price_position", "price_station", "price_charger", "price_software", "install", "maint", "soft_fee",
                     "kwh_price", "rent", "life"]),
    ("和仿真对齐的几个数", ["hits", "eta", "robot_util"]),
    ("手动指定（填 0 表示按公式算）", ["aisles_set", "robots_set", "stations_set"]),
]

DATA_INPUTS = {
    "lines_day": ("平均每天多少订单行", "行"), "days_year": ("每年开工天数", "天"), "units_line": ("平均每行几件", "件"),
    "peak_1": ("忙日倍数（一班）", ""), "peak_2": ("忙日倍数（两班）", ""), "season_ratio": ("旺季是平均的几倍", ""),
    "skus": ("拣货区放多少种商品", "种"), "spare_per_sku": ("每种商品平均多占几个箱位（装不满）", "个"),
    "manual_rate": ("人工每干活一小时拣多少行", "行"), "hits": ("出一次箱平均拣几行", "行"), "eta": ("公式和仿真的比例", ""), "robot_util": ("机器人最多排到几成满", ""),
    "aisles_set": ("巷道数", "条"), "robots_set": ("机器人台数", "台"), "stations_set": ("拣货台数", "个"),
}

_PITCH = f"({{aisle_robot}}+{2 * L.RACK_DEPTH + L.BACK_GAP:g})"
_MPITCH = f"({{aisle_manual}}+{2 * L.RACK_DEPTH + L.BACK_GAP:g})"
_BAY = L.PER_BAY * L.SLOT_W

ROWS = [
    ("#", "一、忙的时候每小时要做多少", "", ""),
    ("hours", "每天开工小时", "小时", "{shifts}*{hours_shift}"),
    ("peak", "忙日倍数", "", "IF({shifts}=1,{peak_1},{peak_2})"),
    ("flow", "忙日每小时要拣", "行", "{lines_day}*{peak}/{hours}"),
    ("refills_day", "平均每天补几个料箱", "个", "{lines_day}*{units_line}/{units_tote}"),
    ("moves", "忙日每小时要搬", "箱", "{flow}/{hits}+{refills_day}*{peak}/{hours}"),
    ("#", "二、要多少料箱位", "", ""),
    ("stock_totes", "存货折合几个料箱", "个", "{cover_days}*{lines_day}*{units_line}*{season_ratio}/{units_tote}"),
    ("totes", "加上装不满多占的", "个", "{stock_totes}+{spare_per_sku}*{skus}"),
    ("positions_needed", "需要的料箱位（留空位以后）", "个", UP.format("{totes}/{fill}")),
    ("aisles", "巷道数", "条", "IF({aisles_set}>0,{aisles_set},ROUNDUP(MAX(SQRT({positions_needed}/60),1.3*{moves}/50)-1E-9,0))"),
    ("bays", "每条巷道每侧几组货架", "组", "MAX(1," + UP.format(f"{{positions_needed}}/({2 * L.PER_BAY}*{{levels}}*{{aisles}})") + ")"),
    ("positions", "实际建的料箱位", "个", f"{2 * L.PER_BAY}*{{levels}}*{{aisles}}*{{bays}}"),
    ("rack_length", "巷道长", "米", f"{{bays}}*{_BAY}"),
    ("#", "三、要几台机器人", "", ""),
    ("k", "一趟进几条巷道", "条", "MAX(1,MIN({carry},{aisles},{carry}*{aisles}/60))"),
    ("width", "货架区宽", "米", f"{{aisles}}*{_PITCH}"),
    ("metres", "一趟走多远", "米",
     "{k}*2*(1.5+{rack_length}*({carry}/{k})/({carry}/{k}+1))+2*({width}/3+2)+({k}-1)*{width}/{aisles}"),
    ("t_drive", "一趟走路", "秒", "{metres}/{v}+(2*{k}+{carry})*{v}/{acc}"),
    ("t_lift", "一趟升降", "秒", "4*{carry}*{level_pitch}*INT({levels}*{levels}/4)/{levels}/{v_lift}"),
    ("t_handle", "一趟取放", "秒", "2*{carry}*({t_fork}+{t_hand})"),
    ("rate", "一台机器人每小时搬", "箱", "3600*{carry}/({t_drive}+{t_lift}+{t_handle})*{eta}"),
    ("charge_loss", "白天充电占去的时间", "", "MAX(0,{hours}-{run_h})/(1+{run_h}/{charge_h})/{hours}"),
    ("robots_exact", "机器人（一刻不停地干时）", "台", "{moves}/({rate}*{uptime}*(1-{charge_loss}))"),
    ("robots", "机器人", "台", "IF({robots_set}>0,{robots_set}," + UP.format("{robots_exact}/{robot_util}") + ")"),
    ("chargers", "充电桩（两班多备一个）", "个", "MAX(1," + UP.format("{robots}*{charge_h}/({run_h}+{charge_h})") + ")+{shifts}-1"),
    ("#", "四、要几个拣货台", "", ""),
    ("t_station", "拣货台一行要", "秒", "{t_tote}/{hits}+{t_line}+{t_unit}*({units_line}-1)"),
    ("stations", "拣货台", "个", "IF({stations_set}>0,{stations_set},MAX(1," + UP.format("{flow}*{t_station}/3600/{station_util}") + "))"),
    ("refill_stations", "补货台", "个", "MAX(1," + UP.format("{refills_day}*{peak}*{t_refill}/3600/{hours}/{station_util}") + ")"),
    ("#", "五、占多大地方（都不含整箱区和打包区）", "", ""),
    ("area", "机器人仓", "平方米",
     f"(MAX({{width}},({{stations}}+{{refill_stations}})*{L.STATION_PITCH:g}+{{chargers}}*{L.CHARGER_PITCH:g})+{2 * L.SIDE_MARGIN:g})"
     f"*({{rack_length}}+{L.REAR_MARGIN + L.FRONT_LANE + L.STATION_DEPTH:g})"),
    ("manual_aisles", "人工仓通道数", "条", "MAX(1," + UP.format(f"SQRT({{positions_needed}}/({2 * L.PER_BAY}*{{shelf_levels}})*{_BAY}/{_MPITCH})") + ")"),
    ("manual_bays", "人工仓每条通道每侧几组货架", "组", "MAX(1," + UP.format(f"{{positions_needed}}/({2 * L.PER_BAY}*{{shelf_levels}}*{{manual_aisles}})") + ")"),
    ("manual_area", "人工仓", "平方米",
     f"({{manual_aisles}}*{_MPITCH}+{2 * L.SIDE_MARGIN:g})*({{manual_bays}}*{_BAY}+{2 * L.MANUAL_LANE + L.MANUAL_DESK:g})"),
    ("#", "六、要多少人工（平均每天付薪小时）", "", ""),
    ("pay", "一个人一年工资", "英镑", "{wage}*{week_hours}*52"),
    ("hour_cost", "干活一小时雇主要花", "英镑",
     "({pay}+{ni_rate}*MAX(0,{pay}-{ni_from})+{pension_rate}*MAX(0,{pay}-{pension_from}))/({week_hours}*(52-{holiday_weeks}))"),
    ("people_h", "机器人仓", "小时", "({lines_day}*{t_station}+{refills_day}*{t_refill})/3600/{paid_ratio}+{care_h}"),
    ("manual_h", "人工仓", "小时", "({lines_day}/{manual_rate}+{refills_day}*({t_refill}+{t_refill_walk})/3600)/{paid_ratio}"),
    ("work_h_day", "机器人每天一共干几小时（平常一趟背不满，按最快的七成算）", "小时", f"({{lines_day}}/{{hits}}+{{refills_day}})/({{rate}}*{USUAL_PACE})"),
    ("#", "七、投资（英镑）", "", ""),
    ("equip", "机器人、拣货台、充电桩", "英镑", "{robots}*{price_robot}+({stations}+{refill_stations})*{price_station}+{chargers}*{price_charger}"),
    ("racks", "货架和料箱", "英镑", "{positions}*{price_position}"),
    ("invest", "一共要投", "英镑", "({equip}+{racks})*(1+{install})+{price_software}"),
    ("#", "八、每年花费（英镑）", "", ""),
    ("robot_labour", "机器人仓：人工", "英镑", "{people_h}*{days_year}*{hour_cost}*(1+{night_extra}*({shifts}-1)/{shifts})"),
    ("maintenance", "机器人仓：维护和软件服务", "英镑", "{maint}*{equip}+{soft_fee}*{price_software}"),
    ("power", "机器人仓：电费", "英镑", "{work_h_day}*{days_year}*{kw}*{kwh_price}"),
    ("robot_rent", "机器人仓：租金", "英镑", "{area}*{rent}"),
    ("robot_year", "机器人仓：每年合计", "英镑", "{robot_labour}+{maintenance}+{power}+{robot_rent}"),
    ("manual_labour", "人工仓：人工", "英镑", "{manual_h}*{days_year}*{hour_cost}"),
    ("manual_rent", "人工仓：租金", "英镑", "{manual_area}*{rent}"),
    ("manual_year", "人工仓：每年合计", "英镑", "{manual_labour}+{manual_rent}"),
    ("saving", "每年省下", "英镑", "{manual_year}-{robot_year}"),
    ("#", "九、划不划算", "", ""),
    ("payback", "几年回本", "年", "IF({saving}>0,{invest}/{saving},{NEVER})"),
    ("robot_total", "机器人仓：用到设备报废一共花", "英镑", "{invest}+{life}*{robot_year}"),
    ("manual_total", "人工仓：同样年数一共花", "英镑", "{life}*{manual_year}"),
]

NEVER_XL, NEVER_JS = '"回不了本"', "Infinity"
_NAME = re.compile(r"\{(\w+)\}")


def names(formula: str) -> list[str]:
    return [n for n in _NAME.findall(formula) if n != "NEVER"]


def excel(formula: str, ref) -> str:
    """ref(name) -> cell reference."""
    return "=" + _NAME.sub(lambda m: NEVER_XL if m[1] == "NEVER" else ref(m[1]), formula)


def javascript() -> str:
    """Body of ``function evaluate(x)``: every row in order, results in r."""
    computed = set()
    lines = ["  const r = {};"]
    for key, _, _, f in ROWS:
        if key == "#":
            continue

        def sub(m):
            n = m[1]
            return NEVER_JS if n == "NEVER" else f"r.{n}" if n in computed else f"x.{n}"
        js = _NAME.sub(sub, f)
        js = re.sub(r"(?<![<>=!])=(?!=)", "===", js)
        lines.append(f"  r.{key} = {js};")
        computed.add(key)
    return "\n".join(lines + ["  return r;"])


JS_FUNCTIONS = """const MAX = Math.max, MIN = Math.min, SQRT = Math.sqrt, INT = Math.floor;
const IF = (c, a, b) => (c ? a : b);
const ROUNDUP = (v) => Math.ceil(v);"""
