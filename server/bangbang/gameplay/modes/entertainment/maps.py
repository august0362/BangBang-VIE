"""Geometry definitions and hazard helpers for entertainment maps (80, 81, 130)."""
from __future__ import annotations

import json
import math
from pathlib import Path

from bangbang.persistence.template_repo import table_row

# Maps 80 (Happy Farm) and 81 (Happy Christmas): walls, boxes, start and item points of the original game files.
# client/dist/bundles/happy_maps.js holds the same walls and boxes.
HAPPY_MAPS = {int(k): v for k, v in json.loads(Path(__file__).with_name("happy_maps.json").read_text("utf-8")).items()}

# Map 130 (Fireball Competition): 2000x1400 volcanic stone island surrounded by lava.
# EffectTemplate 10400311..10400533 defines perimeter lava bands; safe stone island is
# centered at [420..1580] x [310..1090] with two inner volcanic lava craters.
MAP_130_WIDTH = 2000
MAP_130_HEIGHT = 1400
MAP_130_SAFE_ISLAND = (420, 310, 1580, 1090)
MAP_130_LAVA_PITS = (
    (720, 700, 96),
    (1280, 700, 96),
)

_MAP_130_SPAWNS = {
    "1": [
        (540, 480),
        (540, 700),
        (540, 920),
        (680, 420),
        (680, 980),
    ],
    "2": [
        (1460, 480),
        (1460, 700),
        (1460, 920),
        (1320, 420),
        (1320, 980),
    ],
}

_MAP_130_AIR_DROPS = (
    (1000, 700),
    (1000, 480),
    (1000, 920),
    (820, 480),
    (820, 920),
    (1180, 480),
    (1180, 920),
    (600, 700),
    (1400, 700),
    (1000, 390),
)


def is_in_lava(pos: tuple[float, float]) -> bool:
    """Return True if (x, y) on Map 130 is off the stone island or inside a lava pit."""
    x, y = pos
    l, t, r, b = MAP_130_SAFE_ISLAND
    if x < l or x > r or y < t or y > b:
        return True
    for px, py, pr in MAP_130_LAVA_PITS:
        if math.hypot(x - px, y - py) <= pr:
            return True
    return False


def lava_edge_margin(pos: tuple[float, float]) -> float:
    """Signed distance inside safe stone (negative means currently in lava)."""
    x, y = pos
    l, t, r, b = MAP_130_SAFE_ISLAND
    edge_dist = min(x - l, r - x, y - t, b - y)
    for px, py, pr in MAP_130_LAVA_PITS:
        edge_dist = min(edge_dist, math.hypot(x - px, y - py) - pr)
    return edge_dist


def _happy_geometry(map_id: int) -> dict:
    source = HAPPY_MAPS[map_id]
    hp = {t: int(table_row("NpcTemplate_table.xml", nTemplateId=t)["iHp"]) for t in {b[1] for b in source["boxes"]}}
    size = {t: int(table_row("NpcTemplate_table.xml", nTemplateId=t)["iWidth"]) // 2 for t in hp}
    boxes = [[x - size[t], y - size[t], x + size[t], y + size[t]] for _, t, x, y in source["boxes"]]
    return {
        "width": 1656,
        "height": 1656,
        "bounds": [180, 180, 1476, 1476],
        # Type -2 stops tanks only: shells fly over it.
        "walls": [w[:4] for w in source["walls"] if w[4] == -1] + boxes,
        "movement_walls": [w[:4] for w in source["walls"]] + boxes,
        # Everyone fights alone here, so the two room sides simply take turns on the start points.
        "spawns": {"1": source["spawns"][::2], "2": source["spawns"][1::2]},
        "respawns": {"1": source["respawns"][::2], "2": source["respawns"][1::2]},
        "npcs": [{"instance": i, "template": t, "x": x, "y": y, "hp": hp[t], "camp": 0, "happy_box": True}
                 for i, t, x, y in source["boxes"]],
        "robos": [],
        "air_drops": source["drops"],
    }


def geometry_for_map(map_id: int) -> dict:
    """Return BattleMap-compatible arena definition for Maps 80, 81, and 130."""
    mid = int(map_id)
    if mid in HAPPY_MAPS:
        return _happy_geometry(mid)
    if mid == 130:
        # Outer boundary is soft arena clamp; no physical island wall so fireballs knock enemies into lava.
        return {
            "width": MAP_130_WIDTH,
            "height": MAP_130_HEIGHT,
            "bounds": [48, 48, MAP_130_WIDTH - 48, MAP_130_HEIGHT - 48],
            "walls": [],
            "movement_walls": [],
            "spawns": {k: [list(p) for p in v] for k, v in _MAP_130_SPAWNS.items()},
            "respawns": {k: [list(p) for p in v] for k, v in _MAP_130_SPAWNS.items()},
            "npcs": [],
            "robos": [],
            "air_drops": [list(p) for p in _MAP_130_AIR_DROPS],
        }
    raise ValueError(f"Unsupported entertainment map: {map_id}")
