"""Minimal mode-specific bot objectives for Happy and Fireball entertainment modes."""
from __future__ import annotations

import math

from bangbang.gameplay.modes.entertainment.fireball_mode import (
    cast_q_fireball,
    cast_space_skill,
)
from bangbang.gameplay.modes.entertainment.happy_mode import SCORE_CARD_VALUES
from bangbang.gameplay.modes.entertainment.maps import (
    MAP_130_LAVA_PITS,
    MAP_130_SAFE_ISLAND,
    is_in_lava,
    lava_edge_margin,
)


def is_entertainment_enemy(arena, observer, target) -> bool:
    """In Happy Mode, any living tank (other than self) or map box is targetable."""
    if getattr(arena, "entertainment_mode", None) == "happy":
        if target is observer:
            return False
        if target.info.get("npc_template"):
            return bool(getattr(target, "ordinary_obstacle", False))
        return True
    return target.camp != observer.camp


def happy_goal(arena, actor, now: int) -> tuple[str, tuple[int, int]] | None:
    """Prioritize high-value score cards/wheels, destructible boxes, or top-ranked rivals."""
    pk = arena.pk or {}
    pos = actor.position_at(now)
    drops = pk.get("drops") or {}

    best_drop = None
    best_drop_score = -1e9
    for item in drops.values():
        tmpl = int(item.get("template", 0))
        if tmpl in (429, 433):
            continue  # Skip negative-score / hazard lucky wheel drops.
        val = SCORE_CARD_VALUES.get(tmpl, 25 if tmpl == 423 else 15 if tmpl in (427, 431) else 8)
        dist = math.dist(pos, item["pos"])
        score = val * 18.0 - dist
        if score > best_drop_score:
            best_drop_score = score
            best_drop = tuple(item["pos"])
    if best_drop is not None:
        return ("happy_pickup", best_drop)

    boxes = [
        a.position for a in arena.actors.values()
        if a.alive and a.info.get("map_object") and getattr(a, "ordinary_obstacle", False)
    ]
    if boxes:
        nearest = min(boxes, key=lambda pt: math.dist(pos, pt))
        return ("happy_box", (round(nearest[0]), round(nearest[1])))

    ranks = pk.get("happy_ranks") or {}
    rivals = [
        a for a in arena.actors.values()
        if a is not actor and a.alive and not a.info.get("npc_template")
    ]
    if rivals:
        target = min(rivals, key=lambda a: (ranks.get(a.id, 99), math.dist(pos, a.position_at(now))))
        tx, ty = target.position_at(now)
        return ("happy_hunt", (round(tx), round(ty)))
    return None


def _safe_island_point(pos: tuple[float, float]) -> tuple[int, int]:
    """Return a safe stone-island destination away from perimeter & inner lava pits."""
    l, t, r, b = MAP_130_SAFE_ISLAND
    cx, cy = 1000.0, 700.0
    # Pull inside island margins
    sx = max(l + 96, min(r - 96, pos[0]))
    sy = max(t + 96, min(b - 96, pos[1]))
    for px, py, pr in MAP_130_LAVA_PITS:
        dx, dy = sx - px, sy - py
        dist = math.hypot(dx, dy)
        if dist < pr + 72:
            if dist <= 1e-6:
                dx, dy = cx - px, cy - py
                dist = math.hypot(dx, dy) or 1.0
            sx = px + dx / dist * (pr + 84)
            sy = py + dy / dist * (pr + 84)
    sx = max(l + 96, min(r - 96, sx))
    sy = max(t + 96, min(b - 96, sy))
    return (round(sx), round(sy))


def fireball_goal(arena, actor, now: int) -> tuple[str, tuple[int, int]] | None:
    """Escape lava immediately, collect Fireball/Space pickups, or control safe center."""
    pos = actor.position_at(now)
    if is_in_lava(pos) or lava_edge_margin(pos) < 84:
        return ("fireball_escape_lava", _safe_island_point(pos))

    pk = arena.pk or {}
    drops = pk.get("drops") or {}
    safe_drops = [
        item for item in drops.values()
        if not is_in_lava(item["pos"]) and lava_edge_margin(item["pos"]) >= 48
    ]
    if safe_drops:
        nearest = min(safe_drops, key=lambda item: math.dist(pos, item["pos"]))
        if math.dist(pos, nearest["pos"]) <= 480:
            return ("fireball_pickup", tuple(nearest["pos"]))

    enemies = [
        a for a in arena.actors.values()
        if a.camp != actor.camp and a.alive and not a.info.get("npc_template")
    ]
    if enemies:
        # Favor enemies near the lava edge so Q knockback pushes them off the island.
        target = min(enemies, key=lambda a: (lava_edge_margin(a.position_at(now)), math.dist(pos, a.position_at(now))))
        tx, ty = target.position_at(now)
        if math.dist(pos, (tx, ty)) <= 460:
            return ("fireball_engage", _safe_island_point(pos))
        mid = ((pos[0] + tx) * 0.5, (pos[1] + ty) * 0.5)
        return ("fireball_engage", _safe_island_point(mid))
    return ("fireball_center", (1000, 700))


def fireball_cast_step(arena, actor, seen: list[dict], now: int) -> list:
    """Cast Fireball Q (slot 4) and acquired Space skill (slot 2) deterministically."""
    if not actor.alive or actor.in_stasis():
        return []
    packets: list = []
    pos = actor.position_at(now)
    margin = lava_edge_margin(pos)
    space_kind = getattr(actor, "fireball_space", None)

    if space_kind == "blink" and 0 <= margin < 72 and now >= actor.cooldowns.get(2, 0) and now >= getattr(actor, "fireball_lava_until", 0):
        packets.extend(cast_space_skill(arena, actor, (1000, 700), now))

    enemies = [
        a for a in arena.actors.values()
        if a.camp != actor.camp and a.alive and not a.info.get("npc_template")
    ]
    if not enemies:
        return packets

    best = min(
        enemies,
        key=lambda a: (
            math.dist(pos, a.position_at(now)) > 520,
            lava_edge_margin(a.position_at(now)),
            math.dist(pos, a.position_at(now)),
        ),
    )
    bpos = best.position_at(now)
    dist = math.dist(pos, bpos)
    if dist <= 520 and now >= actor.cooldowns.get(4, 0):
        packets.extend(cast_q_fireball(arena, actor, bpos, now))
    if (
        space_kind
        and space_kind != "blink"
        and dist <= 460
        and now >= actor.cooldowns.get(2, 0)
        and now >= getattr(actor, "fireball_lava_until", 0)
    ):
        packets.extend(cast_space_skill(arena, actor, bpos, now))
    return packets
