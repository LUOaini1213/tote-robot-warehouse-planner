"""Floor plan geometry (metres). One place for every dimension, so that the sizing formula,
the simulation, the drawing and the web page all describe the same building.

x runs along the front of the racks, y runs into the aisles; y = 0 is the front edge of the racks.
Below the racks (y < 0): a front lane for the robots, then the stations and the chargers.
Robots enter an aisle from the front, serve their stops, and back out the same way, one robot per
aisle at a time. That needs no lane at the back.
"""
from __future__ import annotations

import math

SLOT_W = 0.5            # rack width per tote (400 mm tote + clearance + share of the upright)
PER_BAY = 5             # totes side by side in one bay -> 2.5 m bays
RACK_DEPTH = 0.65       # 600 mm tote + clearance
BACK_GAP = 0.10         # between back-to-back racks
FRONT_LANE = 4.0        # two robots pass each other here while others stand at the stations
STATION_DEPTH = 5.0     # buffer shelves, picker, boxes
SIDE_MARGIN = 1.0       # access along the walls on both sides
REAR_MARGIN = 1.0       # access behind the racks
FIRST_LEVEL = 0.30
STATION_PITCH = 5.0     # width reserved for one station
CHARGER_PITCH = 1.5
MANUAL_LANE = 2.5       # cross lane at the front and the back of manual shelving
MANUAL_DESK = 3.0       # cart parking and hand-over strip in front of the shelving


def level_heights(levels: int, pitch: float) -> list[float]:
    return [FIRST_LEVEL + k * pitch for k in range(levels)]


def robot_layout(positions: int, aisles: int, stations: int, chargers: int, p: dict, refills: int = 1) -> dict:
    """``positions`` is what the stock needs; the racks come in whole bays, so a few more get built.
    ``stations`` are picking stations; the refill stations stand to the left of them."""
    levels = int(p["levels"])
    per_bay = 2 * PER_BAY * levels                      # both sides of the aisle
    bays = max(1, math.ceil(positions / (per_bay * aisles) - 1e-9))
    pitch = p["aisle_robot"] + 2 * RACK_DEPTH + BACK_GAP
    width = aisles * pitch
    length = bays * PER_BAY * SLOT_W
    desks = stations + refills
    front = max(width, desks * STATION_PITCH + chargers * CHARGER_PITCH)
    xs = [front_x(i, desks, front - chargers * CHARGER_PITCH) for i in range(desks)]
    depth = length + REAR_MARGIN + FRONT_LANE + STATION_DEPTH
    return {
        "aisles": aisles, "bays": bays, "levels": levels, "per_bay": PER_BAY, "level_pitch": p["level_pitch"],
        "positions": aisles * bays * per_bay, "aisle_pitch": pitch, "rack_width": width, "rack_length": length,
        "aisle_x": [(a + 0.5) * pitch for a in range(aisles)],
        "refill_x": xs[:refills], "station_x": xs[refills:], "chargers": chargers,
        "charger_x": [front - (i + 0.5) * CHARGER_PITCH for i in range(chargers)],
        "front": front, "hall_w": front + 2 * SIDE_MARGIN, "hall_d": depth,
        "area": (front + 2 * SIDE_MARGIN) * depth,
    }


def front_x(i: int, n: int, width: float) -> float:
    return width * (i + 0.5) / n


def manual_layout(positions: int, aisles: int, p: dict) -> dict:
    """Shelving for people: fewer levels, wider aisles, a cross lane at both ends."""
    levels = int(p["shelf_levels"])
    per_bay = 2 * PER_BAY * levels
    bays = max(1, math.ceil(positions / (per_bay * aisles) - 1e-9))
    pitch = p["aisle_manual"] + 2 * RACK_DEPTH + BACK_GAP
    width, length = aisles * pitch, bays * PER_BAY * SLOT_W
    depth = length + 2 * MANUAL_LANE + MANUAL_DESK
    return {"aisles": aisles, "bays": bays, "levels": levels, "per_bay": PER_BAY,
            "positions": aisles * bays * per_bay, "aisle_pitch": pitch, "rack_width": width, "rack_length": length,
            "aisle_x": [(a + 0.5) * pitch for a in range(aisles)],
            "hall_w": width + 2 * SIDE_MARGIN, "hall_d": depth, "area": (width + 2 * SIDE_MARGIN) * depth}
