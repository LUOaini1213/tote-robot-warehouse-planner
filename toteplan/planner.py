"""Sizing and cost by plain formulas. No simulation in here.

``evaluate(x)`` takes one flat dict (demand facts + the parameters in config/params.json) and returns
every intermediate step. The Excel sheet and the web page repeat these formulas (sheet_spec.py); tests
compare the three. ``eta``, ``hits`` and ``robot_util`` are aligned with the simulation, ``manual_rate``
comes from the manual one.
"""
from __future__ import annotations

import math

from . import layout as L

LOOK = 60           # as in the simulation: a robot chooses its trip from this many open requests
AISLE_PER_ROBOT = 1.3
RATE_GUESS = 50     # totes per robot and hour, only used to pick the number of aisles

USUAL_PACE = 0.7    # on a normal day trips are not full, so a working robot moves about 70% of its best rate (simulated: see test_results.py)
ROBOT_UTIL = 0.85   # plan robots 85% full: orders come unevenly, so a fully booked fleet is late. Checked in steps.step_scale


def up(x: float) -> int:
    """Round up, forgiving floating-point dust."""
    return math.ceil(x - 1e-9)


def chargers_for(robots: int, p: dict, shifts: int = 1) -> int:
    """Enough plugs for the robots' share of charging time. One more with two shifts: the robots then have no night to
    fill up, and in the simulation four of them with a single plug miss the service rule (see steps.step_scale)."""
    return max(1, up(robots * p["charge_h"] / (p["run_h"] + p["charge_h"]))) + int(shifts) - 1


def labour_cost(p: dict) -> float:
    """What one hour of actual work costs the employer: pay, National Insurance, pension, paid holiday."""
    pay = p["wage"] * p["week_hours"] * 52
    extra = p["ni_rate"] * max(0, pay - p["ni_from"]) + p["pension_rate"] * max(0, pay - p["pension_from"])
    return (pay + extra) / (p["week_hours"] * (52 - p["holiday_weeks"]))


def lift_mean(levels: int, pitch: float) -> float:
    """Mean height difference between a rack level and the middle of the rack."""
    return pitch * (levels * levels // 4) / levels


def trip_seconds(x: dict, aisles: int, rack_length: float) -> dict:
    """One full robot trip: ``carry`` totes out, ``carry`` totes back."""
    n = x["carry"]
    k = max(1, min(n, aisles, n * aisles / LOOK))                   # aisles visited
    m = n / k                                                        # stops in each
    width = aisles * (x["aisle_robot"] + 2 * L.RACK_DEPTH + L.BACK_GAP)
    metres = (k * 2 * (1.5 + rack_length * m / (m + 1))              # into the aisles and back out
              + 2 * (width / 3 + 2.0) + (k - 1) * width / aisles)    # along the front lane, to and from the station
    moves = 2 * k + n
    return {
        "aisles_visited": k, "metres": metres,
        "t_drive": metres / x["v"] + moves * x["v"] / x["acc"],
        "t_lift": 4 * n * lift_mean(int(x["levels"]), x["level_pitch"]) / x["v_lift"],
        "t_fork": 2 * n * x["t_fork"],
        "t_hand": 2 * n * x["t_hand"],
    }


def evaluate(x: dict) -> dict:
    """Optional overrides in x: aisles, robots, stations, chargers (0 or missing = use the formula)."""
    r: dict = {}
    # 1. flow in a design hour. peak_1 (peak_2 with two shifts) says how many times faster than the average
    #    a busy day has to run so that the orders of the day still get out in time
    r["hours"] = x["shifts"] * x["hours_shift"]
    r["peak"] = x["peak_1"] if x["shifts"] == 1 else x["peak_2"]
    r["flow"] = x["lines_day"] * r["peak"] / r["hours"]
    r["refills_day"] = x["lines_day"] * x["units_line"] / x["units_tote"]
    r["moves"] = r["flow"] / x["hits"] + r["refills_day"] * r["peak"] / r["hours"]
    # 2. tote positions
    r["stock_totes"] = x["cover_days"] * x["lines_day"] * x["units_line"] * x["season_ratio"] / x["units_tote"]
    r["totes"] = r["stock_totes"] + x["spare_per_sku"] * x["skus"]
    r["positions_needed"] = up(r["totes"] / x["fill"])
    # 3. rack block
    r["aisles"] = int(x.get("aisles") or up(max(math.sqrt(r["positions_needed"] / 60), AISLE_PER_ROBOT * r["moves"] / RATE_GUESS)))
    per_bay = 2 * L.PER_BAY * int(x["levels"])
    r["bays"] = max(1, up(r["positions_needed"] / (per_bay * r["aisles"])))
    r["positions"] = per_bay * r["aisles"] * r["bays"]
    r["rack_length"] = r["bays"] * L.PER_BAY * L.SLOT_W
    # 4. robots
    t = trip_seconds(x, r["aisles"], r["rack_length"])
    r.update(t)
    r["trip"] = t["t_drive"] + t["t_lift"] + t["t_fork"] + t["t_hand"]
    r["rate"] = 3600 * x["carry"] / r["trip"] * x["eta"]
    r["charge_loss"] = max(0, r["hours"] - x["run_h"]) / (1 + x["run_h"] / x["charge_h"]) / r["hours"]
    r["robots_exact"] = r["moves"] / (r["rate"] * x["uptime"] * (1 - r["charge_loss"]))
    r["robots"] = int(x.get("robots") or up(r["robots_exact"] / x["robot_util"]))
    r["chargers"] = int(x.get("chargers") or chargers_for(r["robots"], x, x["shifts"]))
    # 5. stations
    r["t_station"] = x["t_tote"] / x["hits"] + x["t_line"] + x["t_unit"] * (x["units_line"] - 1)
    r["stations"] = int(x.get("stations") or max(1, up(r["flow"] * r["t_station"] / 3600 / x["station_util"])))
    r["refill_stations"] = max(1, up(r["refills_day"] * r["peak"] * x["t_refill"] / 3600 / r["hours"] / x["station_util"]))
    # 6. floor area, same way of counting for both warehouses
    lay = L.robot_layout(r["positions_needed"], r["aisles"], r["stations"], r["chargers"], x, r["refill_stations"])
    r["area"] = lay["area"]
    man = manual_shape(r["positions_needed"], x)
    r["manual_aisles"], r["manual_area"] = man["aisles"], man["area"]
    # 7. people, hours per average day (paid hours)
    r["hour_cost"] = labour_cost(x)
    r["people_h"] = (x["lines_day"] * r["t_station"] + r["refills_day"] * x["t_refill"]) / 3600 / x["paid_ratio"] + x["care_h"]
    r["manual_h"] = (x["lines_day"] / x["manual_rate"]
                     + r["refills_day"] * (x["t_refill"] + x["t_refill_walk"]) / 3600) / x["paid_ratio"]
    # 8. money
    r["equip"] = (r["robots"] * x["price_robot"] + (r["stations"] + r["refill_stations"]) * x["price_station"]
                  + r["chargers"] * x["price_charger"])
    r["racks"] = r["positions"] * x["price_position"]
    r["invest"] = (r["equip"] + r["racks"]) * (1 + x["install"]) + x["price_software"]
    night = 1 + x["night_extra"] * (x["shifts"] - 1) / x["shifts"]
    r["robot_labour"] = r["people_h"] * x["days_year"] * r["hour_cost"] * night
    r["manual_labour"] = r["manual_h"] * x["days_year"] * r["hour_cost"]
    r["maintenance"] = x["maint"] * r["equip"] + x["soft_fee"] * x["price_software"]
    r["work_h_day"] = (x["lines_day"] / x["hits"] + r["refills_day"]) / (r["rate"] * USUAL_PACE)
    r["power"] = r["work_h_day"] * x["days_year"] * x["kw"] * x["kwh_price"]
    r["robot_rent"], r["manual_rent"] = r["area"] * x["rent"], r["manual_area"] * x["rent"]
    r["robot_year"] = r["robot_labour"] + r["maintenance"] + r["power"] + r["robot_rent"]
    r["manual_year"] = r["manual_labour"] + r["manual_rent"]
    r["saving"] = r["manual_year"] - r["robot_year"]
    r["payback"] = r["invest"] / r["saving"] if r["saving"] > 0 else math.inf
    r["robot_total"] = r["invest"] + x["life"] * r["robot_year"]
    r["manual_total"] = x["life"] * r["manual_year"]
    return r


def manual_shape(positions: int, p: dict) -> dict:
    """Manual shelving with about the same width as length."""
    per_bay = 2 * L.PER_BAY * int(p["shelf_levels"])
    pitch = p["aisle_manual"] + 2 * L.RACK_DEPTH + L.BACK_GAP
    aisles = max(1, up(math.sqrt(positions / per_bay * L.PER_BAY * L.SLOT_W / pitch)))
    return L.manual_layout(positions, aisles, p)


def verdict(payback: float, life: float) -> str:
    """Fixed before any result was known (docs/design_zh.md)."""
    return "值得买" if payback <= 5 else "看条件" if payback <= life else "不建议买"
