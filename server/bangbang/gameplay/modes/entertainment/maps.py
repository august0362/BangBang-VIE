"""Geometry definitions and hazard helpers for entertainment maps (80, 81, 130)."""
from __future__ import annotations

import math

# Map 80 (Happy Farm) & Map 81 (Happy Christmas): 1656x1656 (69x69 cells of 24px).
# Outer fence encloses playable interior [144..1512] x [144..1512].
_HAPPY_OUTER_WALLS = (
    (0, 0, 1656, 144),
    (0, 1512, 1656, 1656),
    (0, 144, 144, 1512),
    (1512, 144, 1656, 1512),
)

_MAP_80_WALLS = _HAPPY_OUTER_WALLS + (
    # Top-left & top-right hedge/fence clusters
    (456, 384, 696, 480),
    (1008, 312, 1248, 408),
    # Center scarecrow enclosure (top hedge, scarecrow pillar, bottom hedge)
    (696, 672, 960, 744),
    (768, 768, 888, 864),
    (696, 888, 960, 960),
    # Side fence spurs
    (144, 456, 264, 504),
    (144, 816, 360, 888),
    (144, 1152, 264, 1200),
    (1392, 408, 1512, 456),
    (1272, 720, 1512, 792),
    (1392, 1104, 1512, 1152),
    # Bottom-left & bottom-right hedge/fence clusters
    (432, 1176, 648, 1296),
    (960, 1152, 1176, 1248),
)

_MAP_81_WALLS = _HAPPY_OUTER_WALLS + (
    # Top-left & top-right candy clusters
    (360, 312, 576, 432),
    (1080, 288, 1296, 432),
    # Center Christmas tree
    (696, 696, 960, 936),
    # Left & right side fence spurs
    (144, 720, 336, 840),
    (1320, 720, 1512, 840),
    # Bottom-left & bottom-right candy clusters
    (336, 1200, 576, 1320),
    (1080, 1200, 1296, 1320),
)

_HAPPY_SPAWNS = {
    "1": [
        (300, 288),
        (288, 648),
        (288, 1008),
        (540, 828),
        (336, 1368),
    ],
    "2": [
        (1356, 288),
        (1368, 612),
        (1356, 984),
        (1116, 828),
        (1320, 1368),
    ],
}

_HAPPY_BOX_POSITIONS = (
    (828, 288),
    (828, 528),
    (828, 1104),
    (828, 1368),
    (528, 576),
    (1128, 576),
    (528, 1056),
    (1128, 1056),
    (384, 828),
    (1272, 828),
)

_HAPPY_AIR_DROPS = (
    (828, 360),
    (828, 1296),
    (564, 828),
    (1092, 828),
    (360, 480),
    (1296, 480),
    (360, 1176),
    (1296, 1176),
)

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


def _happy_npcs(map_id: int) -> list[dict]:
    return [
        {
            "instance": idx + 1,
            "template": 2000,
            "x": x,
            "y": y,
            "hp": 180,
            "camp": 0,
            "happy_box": True,
        }
        for idx, (x, y) in enumerate(_HAPPY_BOX_POSITIONS)
    ]


def geometry_for_map(map_id: int) -> dict:
    """Return BattleMap-compatible arena definition for Maps 80, 81, and 130."""
    mid = int(map_id)
    if mid == 80:
        walls = [list(r) for r in _MAP_80_WALLS]
        return {
            "width": 1656,
            "height": 1656,
            "bounds": [180, 180, 1476, 1476],
            "walls": walls,
            "movement_walls": [list(r) for r in _MAP_80_WALLS],
            "spawns": {k: [list(p) for p in v] for k, v in _HAPPY_SPAWNS.items()},
            "respawns": {k: [list(p) for p in v] for k, v in _HAPPY_SPAWNS.items()},
            "npcs": _happy_npcs(80),
            "robos": [],
            "air_drops": [list(p) for p in _HAPPY_AIR_DROPS],
        }
    if mid == 81:
        walls = [list(r) for r in _MAP_81_WALLS]
        return {
            "width": 1656,
            "height": 1656,
            "bounds": [180, 180, 1476, 1476],
            "walls": walls,
            "movement_walls": [list(r) for r in _MAP_81_WALLS],
            "spawns": {k: [list(p) for p in v] for k, v in _HAPPY_SPAWNS.items()},
            "respawns": {k: [list(p) for p in v] for k, v in _HAPPY_SPAWNS.items()},
            "npcs": _happy_npcs(81),
            "robos": [],
            "air_drops": [list(p) for p in _HAPPY_AIR_DROPS],
        }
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
