"""Fireball Competition (Map 130) rules: Q Fireball knockbacks, Space pickups, and Lava hazards."""
from __future__ import annotations

import math
import struct

from bangbang.engine.collision import point_at
from bangbang.engine.combat_math import D
from bangbang.gameplay.maps.map_objects import item_packet
from bangbang.gameplay.modes.entertainment.maps import (
    MAP_130_HEIGHT,
    MAP_130_SAFE_ISLAND,
    MAP_130_WIDTH,
    is_in_lava,
)
from bangbang.network.combat_codecs import move_event, scene

FIREBALL_MAP_ID = 130
FIREBALL_DURATION_SEC = 300
FIREBALL_WIN_KILLS = 25
FIREBALL_RESPAWN_MS = 4000
FIREBALL_AIR_DROP_INTERVAL_MS = 7000
FIREBALL_AIR_DROP_COUNT = 5
FIREBALL_MAX_DROPS = 10
FIREBALL_LAVA_CREDIT_WINDOW_MS = 8000

# SkillTemplate IDs from DB:
SKILL_Q_NORMAL = 1040061
SKILL_Q_GIANT = 1040071
SKILL_Q_SCATTER = 1040081
SKILL_Q_POWER = 1040091
SKILL_Q_CRAZY = 1040101

SKILL_S_BLINK = 1040131
SKILL_S_SPRINT = 1040141
SKILL_S_BLACK_HOLE = 1040151
SKILL_S_REFLECT = 1040161
SKILL_S_HOOK = 1040171
SKILL_S_WAVE = 1040181

# SceneItem pickup IDs mapped to Q upgrades and Space skills:
PICKUP_Q_VARIANTS = {
    10201101: ("giant", 1),
    10201102: ("scatter", 1),
    10201103: ("power", 1),
    10201104: ("crazy", 3),
}
PICKUP_SPACE_SKILLS = {
    10201106: "blink",
    10201107: "sprint",
    10201108: "reflect",
    10201109: "black_hole",
    10201110: "hook",
    10201112: "wave",
}
SPACE_SKILL_IDS = {
    "blink": SKILL_S_BLINK,
    "sprint": SKILL_S_SPRINT,
    "reflect": SKILL_S_REFLECT,
    "black_hole": SKILL_S_BLACK_HOLE,
    "hook": SKILL_S_HOOK,
    "wave": SKILL_S_WAVE,
}
AIR_DROP_POOL = tuple(PICKUP_Q_VARIANTS) + tuple(PICKUP_SPACE_SKILLS)

Q_VARIANT_CONFIG = {
    "normal": {"skill_id": SKILL_Q_NORMAL, "cd_ms": 8000, "width": 96, "knock": 240, "count": 1, "spread_deg": 0},
    "giant": {"skill_id": SKILL_Q_GIANT, "cd_ms": 8000, "width": 144, "knock": 300, "count": 1, "spread_deg": 0},
    "scatter": {"skill_id": SKILL_Q_SCATTER, "cd_ms": 8000, "width": 96, "knock": 240, "count": 3, "spread_deg": 18},
    "power": {"skill_id": SKILL_Q_POWER, "cd_ms": 8000, "width": 96, "knock": 480, "count": 1, "spread_deg": 0},
    "crazy": {"skill_id": SKILL_Q_CRAZY, "cd_ms": 200, "width": 96, "knock": 240, "count": 1, "spread_deg": 0},
}


def initialize(arena, now: int) -> None:
    tanks = {
        a.id: [0] * 21
        for a in arena.actors.values()
        if not a.info.get("npc_template")
    }
    arena.pk = {
        "begin": now,
        "end": now + FIREBALL_DURATION_SEC * 1000,
        "finished": False,
        "winner": 0,
        "scores": {1: 0, 2: 0},
        "stats": tanks,
        "fireball_mode": True,
        "drops": {},
        "fireball_air_drop_at": now + 2000,
        "fireball_lava_at": now + 100,
        "fireball_black_holes": [],
        "fireball_projectiles": [],
    }
    for actor in arena.actors.values():
        if not actor.info.get("npc_template"):
            on_spawn(arena, actor, now)
    arena.bot_brains = {}


def on_spawn(arena, actor, now: int) -> None:
    """Apply Fireball +200% Max HP (3x base HP) and reset Q loadout."""
    if not actor.info.get("npc_template"):
        base_hp = D(actor.stats.get("iHp") or actor.max_hp or 1000)
        actor.max_hp = base_hp * D(3)
        actor.hp = actor.max_hp
        actor.info["hp"] = actor.info["max_hp"] = int(actor.max_hp)
    actor.fireball_q = "normal"
    actor.fireball_q_charges = 0
    actor.fireball_space = None
    actor.fireball_lava_until = 0
    actor.fireball_reflect_until = 0
    actor.fireball_sprint_until = 0
    actor.fireball_credit = None
    actor.cooldowns = dict(getattr(actor, "cooldowns", {}) or {})
    actor.cooldowns[4] = 0


def _clamp_arena_dest(pos: tuple[float, float]) -> tuple[int, int]:
    x = max(48, min(MAP_130_WIDTH - 48, round(pos[0])))
    y = max(48, min(MAP_130_HEIGHT - 48, round(pos[1])))
    return (x, y)


def _apply_knockback(target, origin: tuple[float, float], dist_px: float, speed_px_s: int, now: int) -> list:
    tx, ty = target.position_at(now)
    dx, dy = tx - origin[0], ty - origin[1]
    norm = math.hypot(dx, dy)
    if norm <= 1e-6:
        return []
    ux, uy = dx / norm, dy / norm
    dest = _clamp_arena_dest((tx + ux * dist_px, ty + uy * dist_px))
    actual_dist = math.dist((tx, ty), dest)
    if actual_dist < 1:
        return []
    duration = max(40, round(actual_dist * 1000 / max(1, speed_px_s)))
    target.position, target.motion = dest, ((round(tx), round(ty)), dest, now, now + duration)
    target.motion_kind = 1
    target.forced_until = now + duration
    return [scene(moves=(target._move_event(dest, speed_px_s, 1),))]


def _hit_target_with_fireball(arena, caster, target, base_knock: float, origin: tuple[float, float], now: int) -> list:
    packets: list = []
    if now < getattr(target, "fireball_reflect_until", 0):
        # Reflect Shield (10401611): blocks enemy fireball and counters back toward caster.
        target.fireball_reflect_until = 0
        cpos = caster.position_at(now)
        tpos = target.position_at(now)
        packets.extend(_fire_single_ball(arena, target, tpos, cpos, Q_VARIANT_CONFIG["normal"], now, reflected=True))
        return packets

    missing_ratio = max(0.0, float((caster.max_hp - caster.hp) / max(D(1), caster.max_hp)))
    knock_dist = base_knock * (1.0 + missing_ratio)
    target.fireball_credit = (caster.id, caster.generation, now)
    dmg_packets, _ = caster.damage(
        target.max_hp * D("0.05"),
        now,
        target=target,
        school="true",
        no_proc=True,
        credit_override=(caster.id, caster.generation),
    )
    packets.extend(dmg_packets)
    if target.alive:
        packets.extend(_apply_knockback(target, origin, knock_dist, 960, now))
        packets.extend(target._buff(10400613, now, owner=target.id, duration=500))
    return packets


def _fire_single_ball(
    arena,
    caster,
    start: tuple[float, float],
    aim: tuple[float, float],
    cfg: dict,
    now: int,
    *,
    angle_offset_deg: float = 0.0,
    reflected: bool = False,
) -> list:
    dx, dy = aim[0] - start[0], aim[1] - start[1]
    if math.hypot(dx, dy) <= 1e-6:
        dx, dy = (1.0, 0.0) if caster.camp == 1 else (-1.0, 0.0)
    ang = math.atan2(dy, dx) + math.radians(angle_offset_deg)
    ux, uy = math.cos(ang), math.sin(ang)
    fly_range = 528.0
    end = (start[0] + ux * fly_range, start[1] + uy * fly_range)
    half_w = cfg["width"] / 2.0 + 36.0
    ident = caster._new_id(2)
    speed = 920
    packets = [
        scene(
            fires=(
                struct.pack(
                    "<IIhhhhhI",
                    ident,
                    caster.id,
                    round(start[0]),
                    round(start[1]),
                    round(end[0]),
                    round(end[1]),
                    speed,
                    cfg["skill_id"],
                ),
            )
        )
    ]

    # Segment-sweep collision along fireball ray (order by distance along ray)
    hits = []
    for target in arena.actors.values():
        if target.camp == caster.camp or not target.alive or target.info.get("npc_template"):
            continue
        tx, ty = target.position_at(now)
        vx, vy = tx - start[0], ty - start[1]
        proj = vx * ux + vy * uy
        if proj < -36 or proj > fly_range + 36:
            continue
        perp = abs(-vy * ux + vx * uy)
        if perp <= half_w:
            hits.append((proj, target))
    hits.sort(key=lambda pair: pair[0])
    for _, target in hits:
        packets.extend(_hit_target_with_fireball(arena, caster, target, cfg["knock"], start, now))
    return packets


def cast_q_fireball(arena, caster, target_pos: tuple[float, float], now: int) -> list:
    """Cast the active Fireball Q variant (slot 4)."""
    if not caster.alive or caster.in_stasis() or now < caster.cooldowns.get(4, 0):
        return []
    variant = getattr(caster, "fireball_q", "normal") or "normal"
    cfg = Q_VARIANT_CONFIG.get(variant, Q_VARIANT_CONFIG["normal"])
    start = caster.position_at(now)
    packets: list = []

    if cfg["count"] == 1:
        packets.extend(_fire_single_ball(arena, caster, start, target_pos, cfg, now))
    else:
        for deg in (-cfg["spread_deg"], 0.0, cfg["spread_deg"]):
            packets.extend(_fire_single_ball(arena, caster, start, target_pos, cfg, now, angle_offset_deg=deg))

    if variant != "normal":
        charges = max(0, int(getattr(caster, "fireball_q_charges", 1)) - 1)
        caster.fireball_q_charges = charges
        if charges <= 0:
            caster.fireball_q = "normal"
            caster.cooldowns[4] = now + 8000
        else:
            caster.cooldowns[4] = now + cfg["cd_ms"]
    else:
        caster.cooldowns[4] = now + cfg["cd_ms"]
    from bangbang.engine.battle_runtime import TankActions
    packets.append(TankActions._cooldown(caster, 4, True))
    return packets


def cast_space_skill(arena, caster, target_pos: tuple[float, float], now: int) -> list:
    """Cast acquired Fireball Space skill (slot 2), or empty if none acquired."""
    space_kind = getattr(caster, "fireball_space", None)
    if not space_kind or not caster.alive or caster.in_stasis():
        return []
    if now < caster.cooldowns.get(2, 0):
        return []
    if now < getattr(caster, "fireball_lava_until", 0):
        # Lava silences non-Q skills (Rule #5).
        return []

    start = caster.position_at(now)
    packets: list = []
    if space_kind == "blink":
        dist = min(408.0, math.dist(start, target_pos))
        if dist > 1:
            dest = _clamp_arena_dest(point_at(start, target_pos, dist / math.dist(start, target_pos)))
            caster.position, caster.motion = dest, None
            packets.append(scene(moves=(move_event(dest, 1800, 4, caster.id),)))
    elif space_kind == "sprint":
        caster.fireball_sprint_until = now + 6000
        packets.extend(caster._buff(10401411, now, owner=caster.id, duration=6000))
    elif space_kind == "reflect":
        caster.fireball_reflect_until = now + 2500
        packets.extend(caster._buff(10401611, now, owner=caster.id, duration=2500))
    elif space_kind == "black_hole":
        dist = math.dist(start, target_pos)
        center = target_pos if dist <= 480.0 or dist <= 1e-6 else point_at(start, target_pos, 480.0 / dist)
        center = _clamp_arena_dest(center)
        arena.pk.setdefault("fireball_black_holes", []).append({
            "caster_id": caster.id,
            "caster_gen": caster.generation,
            "camp": caster.camp,
            "pos": center,
            "detonate_at": now + 1250,
        })
    elif space_kind == "hook":
        dx, dy = target_pos[0] - start[0], target_pos[1] - start[1]
        norm = math.hypot(dx, dy) or 1.0
        ux, uy = dx / norm, dy / norm
        best = None
        for target in arena.actors.values():
            if target.camp == caster.camp or not target.alive or target.info.get("npc_template"):
                continue
            tx, ty = target.position_at(now)
            proj = (tx - start[0]) * ux + (ty - start[1]) * uy
            perp = abs(-(ty - start[1]) * ux + (tx - start[0]) * uy)
            if 0 <= proj <= 528.0 and perp <= 56.0:
                if best is None or proj < best[0]:
                    best = (proj, target)
        if best is not None:
            target = best[1]
            pull_dest = _clamp_arena_dest((start[0] + ux * 72, start[1] + uy * 72))
            tx, ty = target.position_at(now)
            target.fireball_credit = (caster.id, caster.generation, now)
            target.position, target.motion = pull_dest, ((round(tx), round(ty)), pull_dest, now, now + 280)
            target.motion_kind = 1
            target.forced_until = now + 280
            packets.append(scene(moves=(target._move_event(pull_dest, 1100, 1),)))
    elif space_kind == "wave":
        dx, dy = target_pos[0] - start[0], target_pos[1] - start[1]
        norm = math.hypot(dx, dy) or 1.0
        ux, uy = dx / norm, dy / norm
        for target in list(arena.actors.values()):
            if target.camp == caster.camp or not target.alive or target.info.get("npc_template"):
                continue
            tx, ty = target.position_at(now)
            proj = (tx - start[0]) * ux + (ty - start[1]) * uy
            perp = abs(-(ty - start[1]) * ux + (tx - start[0]) * uy)
            if 0 <= proj <= 744.0 and perp <= 120.0:
                target.fireball_credit = (caster.id, caster.generation, now)
                packets.extend(_apply_knockback(target, start, 460.0, 960, now))
    else:
        return []

    caster.cooldowns[2] = now + 10000
    from bangbang.engine.battle_runtime import TankActions
    packets.append(TankActions._cooldown(caster, 2, True))
    return packets


def on_pickup(arena, actor, item: dict, now: int) -> bool:
    tmpl = int(item["template"])
    if tmpl in PICKUP_Q_VARIANTS:
        variant, charges = PICKUP_Q_VARIANTS[tmpl]
        actor.fireball_q = variant
        actor.fireball_q_charges = charges
        actor.cooldowns[4] = min(actor.cooldowns.get(4, now), now)
        return True
    if tmpl in PICKUP_SPACE_SKILLS:
        actor.fireball_space = PICKUP_SPACE_SKILLS[tmpl]
        actor.cooldowns[2] = min(actor.cooldowns.get(2, now), now)
        return True
    return False


def tick(arena, now: int) -> list:
    pk = arena.pk
    if not pk or pk["finished"]:
        return []
    packets: list = []

    # 1. Process pickups
    drops = pk.setdefault("drops", {})
    tanks = [a for a in arena.actors.values() if a.alive and not a.info.get("npc_template") and not a.in_stasis()]
    for ident, item in list(drops.items()):
        if now >= item.get("expires_at", 0):
            del drops[ident]
            packets.append(scene(removed=(struct.pack("<I", ident),)))
            continue
        for tank in sorted(tanks, key=lambda a: a.id):
            if math.dist(tank.position_at(now), item["pos"]) <= 48 and on_pickup(arena, tank, item, now):
                tmpl = int(item["template"])
                from bangbang.engine.battle_runtime import TankActions
                if tmpl in PICKUP_Q_VARIANTS:
                    packets.append(TankActions._cooldown(tank, 4, True))
                elif tmpl in PICKUP_SPACE_SKILLS:
                    packets.append(TankActions._cooldown(tank, 2, True))
                del drops[ident]
                packets.append(scene(removed=(struct.pack("<I", ident),)))
                break

    # 2. Periodic Fireball/Space air drops (every 7s, up to count=5)
    if now >= pk.get("fireball_air_drop_at", 0):
        spots = list(arena.geometry.data.get("air_drops") or ())
        arena.rng.shuffle(spots)
        room_left = max(0, FIREBALL_MAX_DROPS - len(drops))
        for pos in spots[:min(FIREBALL_AIR_DROP_COUNT, room_left)]:
            item = {
                "id": arena.new_id(4),
                "template": arena.rng.choice(AIR_DROP_POOL),
                "pos": (round(pos[0]), round(pos[1])),
                "spawned_at": now,
                "expires_at": now + 22000,
            }
            drops[item["id"]] = item
            packets.append(item_packet(arena, item))
        pk["fireball_air_drop_at"] = now + FIREBALL_AIR_DROP_INTERVAL_MS

    # 3. Black hole delayed detonations (1.25s delay -> pull within 288px + 0.5s stun)
    remaining_holes = []
    for hole in pk.get("fireball_black_holes", ()):
        if now < hole["detonate_at"]:
            remaining_holes.append(hole)
            continue
        caster = arena.actors.get(hole["caster_id"])
        cx, cy = hole["pos"]
        for tank in list(tanks):
            if tank.camp == hole["camp"]:
                continue
            tx, ty = tank.position_at(now)
            if math.hypot(tx - cx, ty - cy) <= 288.0:
                if caster and caster.generation == hole["caster_gen"]:
                    tank.fireball_credit = (caster.id, caster.generation, now)
                tank.position, tank.motion = (cx, cy), ((round(tx), round(ty)), (cx, cy), now, now + 220)
                tank.motion_kind = 1
                tank.forced_until = now + 220
                packets.append(scene(moves=(tank._move_event((cx, cy), 1100, 1),)))
                if caster:
                    packets.extend(caster._buff(10400191, now, owner=tank.id, duration=500))
    pk["fireball_black_holes"] = remaining_holes

    # 4. Lava damage every 100ms: -15% Max HP/sec (= 1.5% per 100ms), -50% speed, non-Q silence
    if now >= pk.get("fireball_lava_at", 0):
        pk["fireball_lava_at"] = now + 100
        for tank in list(tanks):
            if pk["finished"]:
                break
            pos = tank.position_at(now)
            if not is_in_lava(pos):
                continue
            tank.fireball_lava_until = now + 1000
            packets.extend(tank._buff(10400312, now, owner=tank.id, duration=1100, refresh=True))
            packets.extend(tank._buff(10400313, now, owner=tank.id, duration=1000, refresh=True))
            credit = getattr(tank, "fireball_credit", None)
            attribution = None
            source_actor = tank
            if credit and now - credit[2] <= FIREBALL_LAVA_CREDIT_WINDOW_MS:
                cand = arena.actors.get(credit[0])
                if cand and cand.generation == credit[1] and cand.camp != tank.camp:
                    attribution = (cand.id, cand.generation)
                    source_actor = cand
            dmg = tank.max_hp * D("0.015")
            dmg_packets, _ = source_actor.damage(
                dmg,
                now,
                target=tank,
                school="true",
                periodic=True,
                no_proc=True,
                credit_override=attribution,
            )
            packets.extend(dmg_packets)

    if not pk["finished"] and (now >= pk["end"] or max(pk["scores"].values()) >= FIREBALL_WIN_KILLS):
        from bangbang.gameplay.modes.pvp.pk_rules import finish
        packets.extend(finish(arena, now))
    return packets
