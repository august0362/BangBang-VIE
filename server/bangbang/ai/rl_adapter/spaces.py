"""Observation space, action space, reward config, and wire codecs for BangBang RL (M8).

All observation and action-encoding helpers are strictly read-only:
- Zero mutation of BattleArena or actor state (including internal caches).
- Zero consumption of BattleArena.rng or global random state.
- All observation outputs are guaranteed finite floats of fixed length OBS_DIM.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Any, Iterable

RL_SKILL_TO_WIRE_SLOT: dict[int, int] = {
    1: 1,   # E
    2: 2,   # Space
    3: 10,  # R (Ultimate)
    4: 4,   # Guild active
}

SELF_DIM = 22
GLOBAL_DIM = 4
MAX_ALLIES = 4
ALLY_FEAT_DIM = 8
MAX_ENEMIES = 5
ENEMY_FEAT_DIM = 10
MAX_OBJECTIVES = 2
OBJ_FEAT_DIM = 6

ALLY_OFFSET = SELF_DIM + GLOBAL_DIM                           # 26
ENEMY_OFFSET = ALLY_OFFSET + MAX_ALLIES * ALLY_FEAT_DIM       # 58
OBJ_OFFSET = ENEMY_OFFSET + MAX_ENEMIES * ENEMY_FEAT_DIM      # 108
OBS_DIM = OBJ_OFFSET + MAX_OBJECTIVES * OBJ_FEAT_DIM          # 120


@dataclass(frozen=True)
class AgentAction:
    """Structured per-agent RL action mapped to authoritative wire packets."""

    move_dir: int = 8       # 0..7 compass DIRECTIONS, 8=stop, <0=no move cmd
    attack: bool = False    # True -> C510 basic attack
    skill: int = 0          # 0=none, 1=E(slot 1), 2=Space(slot 2), 3=R(slot 10), 4=Guild(slot 4)
    aim_dx: float = 0.0     # normalized aim offset X in [-1.0, 1.0]
    aim_dy: float = 0.0     # normalized aim offset Y in [-1.0, 1.0]
    target_id: int = 0      # optional explicit target object_id for C503


@dataclass(frozen=True)
class RewardConfig:
    """Dense & terminal reward weights derived from arena.pk['stats']."""

    kill: float = 1.0
    death: float = -1.0
    assist: float = 0.3
    hero_damage_scale: float = 0.0005
    structure_damage_scale: float = 0.0005
    damage_taken_scale: float = -0.0002
    win: float = 5.0
    loss: float = -5.0
    draw: float = 0.0
    step_penalty: float = 0.0


def _finite(val: float, default: float = 0.0) -> float:
    return float(val) if math.isfinite(val) else default


def _clamp(val: float, lo: float, hi: float) -> float:
    if not math.isfinite(val):
        return 0.0
    if val < lo:
        return lo
    if val > hi:
        return hi
    return val


def _actor_shield_total(actor: Any, now: int) -> float:
    shields = actor.shields
    if not shields:
        return 0.0
    total = 0.0
    for s in shields:
        if s.expires_ms > now:
            total += float(s.remaining)
    return total


def _actor_velocity_norm(actor: Any, now: int) -> tuple[float, float]:
    motion = actor.motion
    if motion is None:
        return 0.0, 0.0
    start, dest, begin, end = motion
    if now >= end:
        return 0.0, 0.0
    dx = dest[0] - start[0]
    dy = dest[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist <= 1e-6:
        return 0.0, 0.0
    return dx / dist, dy / dist


def _is_objective_actor(actor: Any) -> bool:
    info = actor.info
    return bool(
        info.get("robo")
        or info.get("base")
        or info.get("base_robot")
        or info.get("map_turret")
        or info.get("bomb_cart")
        or info.get("totem")
        or info.get("mascot")
        or info.get("cow")
    )


def _precompute_frame_view(arena: Any) -> dict[str, Any]:
    """Read-only frame snapshot shared across all actors in a single tick."""
    now = int(arena.clock())
    geom = arena.geometry
    width = float(max(1, geom.width))
    height = float(max(1, geom.height))
    diag = math.hypot(width, height)

    # Count active buffs per actor without touching actor caches.
    buff_counts: dict[int, int] = {}
    for (owner_id, _template), (_ident, end_ms) in arena.active_buffs.items():
        if end_ms > now:
            buff_counts[owner_id] = buff_counts.get(owner_id, 0) + 1

    heroes: list[tuple[int, Any, tuple[int, int], float, float, float]] = []
    objectives: list[tuple[int, Any, tuple[int, int], float]] = []

    # Read-only fast path: reuse BattleArena's already-built partition cache if valid
    # without ever mutating arena state.
    actors_map = arena.actors
    cached = getattr(arena, "_actor_part_cache", None)
    if (
        cached is not None
        and len(cached) >= 8
        and cached[0] == len(actors_map)
        and (not actors_map or cached[1] == next(reversed(actors_map)))
    ):
        for act in cached[2]:
            info = act.info
            if not info.get("npc_template"):
                pos = act.position_at(now)
                max_hp = max(1.0, float(act.max_hp))
                hp_frac = _clamp(float(act.hp) / max_hp, 0.0, 1.0)
                shield_frac = _clamp(_actor_shield_total(act, now) / max_hp, 0.0, 1.0)
                speed_norm = _clamp(float(getattr(act, "last_speed", 0)) / 500.0, 0.0, 2.0)
                heroes.append((act.id, act, pos, hp_frac, shield_frac, speed_norm))
            elif _is_objective_actor(act):
                pos = act.position_at(now)
                max_hp = max(1.0, float(act.max_hp))
                hp_frac = _clamp(float(act.hp) / max_hp, 0.0, 1.0)
                objectives.append((act.id, act, pos, hp_frac))
        for act in cached[7]:
            pos = act.position_at(now)
            max_hp = max(1.0, float(act.max_hp))
            hp_frac = _clamp(float(act.hp) / max_hp, 0.0, 1.0)
            objectives.append((act.id, act, pos, hp_frac))
    else:
        for aid, act in actors_map.items():
            info = act.info
            if not info.get("npc_template"):
                pos = act.position_at(now)
                max_hp = max(1.0, float(act.max_hp))
                hp_frac = _clamp(float(act.hp) / max_hp, 0.0, 1.0)
                shield_frac = _clamp(_actor_shield_total(act, now) / max_hp, 0.0, 1.0)
                speed_norm = _clamp(float(getattr(act, "last_speed", 0)) / 500.0, 0.0, 2.0)
                heroes.append((aid, act, pos, hp_frac, shield_frac, speed_norm))
            elif _is_objective_actor(act):
                pos = act.position_at(now)
                max_hp = max(1.0, float(act.max_hp))
                hp_frac = _clamp(float(act.hp) / max_hp, 0.0, 1.0)
                objectives.append((aid, act, pos, hp_frac))

    heroes.sort(key=lambda item: item[0])

    pk = arena.pk
    if pk:
        begin = int(pk.get("begin", now))
        end = int(pk.get("end", begin + 240_000))
        elapsed_frac = _clamp((now - begin) / max(1.0, float(end - begin)), 0.0, 1.0)
        scores = pk.get("scores", {1: 0, 2: 0})
        pk_stats = pk.get("stats", {})
    else:
        elapsed_frac = 0.0
        scores = {1: 0, 2: 0}
        pk_stats = {}

    return {
        "now": now,
        "width": width,
        "height": height,
        "diag": diag,
        "buff_counts": buff_counts,
        "heroes": heroes,
        "objectives": objectives,
        "elapsed_frac": elapsed_frac,
        "scores": scores,
        "pk_stats": pk_stats,
    }


def _build_obs_from_view(arena: Any, actor_id: int, view: dict[str, Any]) -> list[float]:
    actor = arena.actors.get(actor_id)
    if actor is None:
        return [0.0] * OBS_DIM

    now: int = view["now"]
    width: float = view["width"]
    height: float = view["height"]
    diag: float = view["diag"]

    px, py = actor.position_at(now)
    vx, vy = _actor_velocity_norm(actor, now)
    max_hp = max(1.0, float(actor.max_hp))
    hp_frac = _clamp(float(actor.hp) / max_hp, 0.0, 1.0)
    shield_frac = _clamp(_actor_shield_total(actor, now) / max_hp, 0.0, 1.0)

    max_mp = float(actor.stats.get("iMp", 0) or 0)
    cur_mp = float(getattr(actor, "mp", max_mp))
    mp_frac = _clamp(cur_mp / max_mp, 0.0, 1.0) if max_mp > 0.0 else 0.0

    camp = int(actor.camp)
    camp_sign = 1.0 if camp == 1 else -1.0
    speed_norm = _clamp(float(getattr(actor, "last_speed", 0)) / 500.0, 0.0, 2.0)
    fire_range = float(actor.stats.get("nFireRange", 450) or 450)
    fire_range_norm = _clamp(fire_range / 1000.0, 0.0, 2.0)

    cds = actor.cooldowns
    cd_basic = _clamp(max(0, int(cds.get(0, 0)) - now) / 2_000.0, 0.0, 1.0)
    cd_e = _clamp(max(0, int(cds.get(1, 0)) - now) / 15_000.0, 0.0, 1.0)
    cd_space = _clamp(max(0, int(cds.get(2, 0)) - now) / 20_000.0, 0.0, 1.0)
    cd_r = _clamp(max(0, int(cds.get(10, 0)) - now) / 60_000.0, 0.0, 1.0)
    if actor.info['tank_id'] == 10000042 and not actor.evolution_requirement_met(now):
        cd_r = 1.0
    if actor.info['tank_id'] == 10000046:
        _, count, end = actor.r_action(now)
        cd_r = _clamp(max(0, end - now) / 60_000.0, 0.0, 1.0) if count else 1.0
        if actor.rush:
            cd_e = _clamp(max(0, actor.rush['finish'] - now) / 15_000.0, 0.0, 1.0)
    guild_ready = int(getattr(actor, "guild_ready_at", 0) or 0)
    cd_guild = _clamp(max(0, guild_ready - now) / 60_000.0, 0.0, 1.0)

    forced = 1.0 if now < int(getattr(actor, "forced_until", 0) or 0) else 0.0
    buff_norm = _clamp(view["buff_counts"].get(actor_id, 0) / 10.0, 0.0, 1.0)

    stat_row = view["pk_stats"].get(actor_id)
    if stat_row is not None and len(stat_row) >= 4:
        deaths_norm = _clamp(stat_row[0] / 25.0, 0.0, 2.0)
        kills_norm = _clamp(stat_row[1] / 25.0, 0.0, 2.0)
        assists_norm = _clamp(stat_row[3] / 25.0, 0.0, 2.0)
    else:
        deaths_norm = kills_norm = assists_norm = 0.0

    battle_level_norm = _clamp(float(actor.info.get("battle_level", 1)) / 20.0, 0.0, 1.0)

    own_score = float(view["scores"].get(camp, 0))
    enemy_score = float(view["scores"].get(3 - camp, 0))
    own_score_norm = _clamp(own_score / 25.0, 0.0, 2.0)
    enemy_score_norm = _clamp(enemy_score / 25.0, 0.0, 2.0)
    score_diff_norm = _clamp((own_score - enemy_score) / 25.0, -1.0, 1.0)

    obs: list[float] = [
        # Self (22)
        _clamp(px / width, 0.0, 1.0),
        _clamp(py / height, 0.0, 1.0),
        _finite(vx),
        _finite(vy),
        1.0 if actor.alive else 0.0,
        hp_frac,
        shield_frac,
        mp_frac,
        camp_sign,
        speed_norm,
        fire_range_norm,
        cd_basic,
        cd_e,
        cd_space,
        cd_r,
        cd_guild,
        forced,
        buff_norm,
        kills_norm,
        deaths_norm,
        assists_norm,
        battle_level_norm,
        # Global match state (4)
        view["elapsed_frac"],
        own_score_norm,
        enemy_score_norm,
        score_diff_norm,
    ]

    # Allies (MAX_ALLIES * 8 = 32) and Enemies (MAX_ENEMIES * 10 = 50), sorted by actor.id.
    allies_added = 0
    enemies_added = 0
    enemy_feats: list[float] = []

    for aid, other, (ox, oy), o_hp, o_sh, o_spd in view["heroes"]:
        if aid == actor_id:
            continue
        dx = ox - px
        dy = oy - py
        dist = math.hypot(dx, dy)
        rel_dx = _clamp(dx / width, -1.0, 1.0)
        rel_dy = _clamp(dy / height, -1.0, 1.0)
        dist_norm = _clamp(dist / diag, 0.0, 1.0)
        o_alive = 1.0 if other.alive else 0.0

        if other.camp == camp:
            if allies_added < MAX_ALLIES:
                is_moving = 1.0 if (other.motion is not None and now < other.motion[3]) else 0.0
                obs.extend((1.0, o_alive, rel_dx, rel_dy, dist_norm, o_hp, o_sh, is_moving))
                allies_added += 1
        else:
            if enemies_added < MAX_ENEMIES:
                in_range = 1.0 if (o_alive > 0.5 and dist <= fire_range) else 0.0
                untargetable = 1.0 if other.info.get("untargetable", False) else 0.0
                enemy_feats.extend(
                    (1.0, o_alive, rel_dx, rel_dy, dist_norm, o_hp, o_sh, in_range, untargetable, o_spd)
                )
                enemies_added += 1

    if allies_added < MAX_ALLIES:
        obs.extend([0.0] * ((MAX_ALLIES - allies_added) * ALLY_FEAT_DIM))
    obs.extend(enemy_feats)
    if enemies_added < MAX_ENEMIES:
        obs.extend([0.0] * ((MAX_ENEMIES - enemies_added) * ENEMY_FEAT_DIM))

    # Nearest enemy/neutral objectives (MAX_OBJECTIVES * 6 = 12).
    obj_candidates: list[tuple[int, float, int, float, float, float, float, float]] = []
    for oid, obj, (ox, oy), obj_hp in view["objectives"]:
        if obj.camp == camp:
            continue
        dx = ox - px
        dy = oy - py
        dist = math.hypot(dx, dy)
        obj_candidates.append(
            (
                0 if obj.alive else 1,
                dist,
                oid,
                1.0 if obj.alive else 0.0,
                _clamp(dx / width, -1.0, 1.0),
                _clamp(dy / height, -1.0, 1.0),
                _clamp(dist / diag, 0.0, 1.0),
                obj_hp,
            )
        )
    obj_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    objs_added = 0
    for item in obj_candidates[:MAX_OBJECTIVES]:
        obs.extend((1.0, item[3], item[4], item[5], item[6], item[7]))
        objs_added += 1
    if objs_added < MAX_OBJECTIVES:
        obs.extend([0.0] * ((MAX_OBJECTIVES - objs_added) * OBJ_FEAT_DIM))

    return obs


def build_observation(arena: Any, actor_id: int) -> list[float]:
    """Build a strictly read-only, finite float observation vector of length OBS_DIM."""
    view = _precompute_frame_view(arena)
    return _build_obs_from_view(arena, actor_id, view)


def build_observations_batch(arena: Any, actor_ids: Iterable[int]) -> dict[int, list[float]]:
    """Build observations for multiple actors sharing one read-only frame scan."""
    view = _precompute_frame_view(arena)
    return {aid: _build_obs_from_view(arena, aid, view) for aid in actor_ids}


def action_to_commands(
    arena: Any,
    actor_id: int,
    action: AgentAction,
) -> list[tuple[int, bytes]]:
    """Translate an AgentAction into authoritative Sixcube wire payloads.

    Wire formats:
      - 501 Move  : struct.pack('<HHBI', x, y, direction, scene_id)
      - 510 Attack: struct.pack('<Ihhhh', scene_id, sx, sy, aim_x, aim_y)
      - 503 Skill : struct.pack('<IIBhh', scene_id, target_id, slot, aim_x, aim_y)
        with RL skill mapping: 1->1 (E), 2->2 (Space), 3->10 (R), 4->4 (Guild).
    """
    actor = arena.actors.get(actor_id)
    if actor is None or not actor.alive:
        return []

    now = int(arena.clock())
    geom = arena.geometry
    scene_id = int(arena.scene_id)

    px, py = actor.position_at(now)
    sx = max(0, min(int(geom.width), int(round(px))))
    sy = max(0, min(int(geom.height), int(round(py))))

    commands: list[tuple[int, bytes]] = []

    move_dir = int(action.move_dir)
    if 0 <= move_dir <= 8:
        ux = max(0, min(65535, sx))
        uy = max(0, min(65535, sy))
        commands.append((501, struct.pack("<HHBI", ux, uy, move_dir, scene_id)))

    needs_aim = bool(action.attack) or (int(action.skill) in RL_SKILL_TO_WIRE_SLOT)
    if needs_aim:
        dx = _clamp(float(action.aim_dx), -1.0, 1.0)
        dy = _clamp(float(action.aim_dy), -1.0, 1.0)
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            dx = 1.0 if actor.camp == 1 else -1.0
            dy = 0.0
        fire_range = max(100.0, float(actor.stats.get("nFireRange", 450) or 450))
        aim_x = max(0, min(int(geom.width), int(round(sx + dx * fire_range))))
        aim_y = max(0, min(int(geom.height), int(round(sy + dy * fire_range))))
        if aim_x == sx and aim_y == sy:
            aim_x = min(int(geom.width), sx + 1) if sx < int(geom.width) else max(0, sx - 1)
        sx_i16 = max(-32768, min(32767, sx))
        sy_i16 = max(-32768, min(32767, sy))
        ax_i16 = max(-32768, min(32767, aim_x))
        ay_i16 = max(-32768, min(32767, aim_y))

        if action.attack:
            commands.append((510, struct.pack("<Ihhhh", scene_id, sx_i16, sy_i16, ax_i16, ay_i16)))

        wire_slot = RL_SKILL_TO_WIRE_SLOT.get(int(action.skill))
        if wire_slot is not None:
            target_id = max(0, int(action.target_id))
            commands.append(
                (503, struct.pack("<IIBhh", scene_id, target_id, wire_slot, ax_i16, ay_i16))
            )

    return commands
