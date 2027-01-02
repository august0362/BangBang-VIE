"""Happy Mode (Maps 80 & 81) rules: individual score ranking, drops, and higher-rank kill bonuses."""
from __future__ import annotations

import math
import struct

from bangbang.engine.combat_math import D
from bangbang.gameplay.maps.map_objects import MapObject, item_packet, rebuild_geometry
from bangbang.network.combat_codecs import scene

HAPPY_MAP_IDS = (80, 81)
HAPPY_DURATION_SEC = 240
HAPPY_RESPAWN_MS = 3000
HAPPY_AIR_DROP_INTERVAL_MS = 30000
HAPPY_AIR_DROP_COUNT = 3
HAPPY_BOX_RESPAWN_INTERVAL_MS = 20000
HAPPY_MAX_DROPS = 16
# The original maps hold 120 to 167 boxes, so only some drop a card and only a few come back at a time.
HAPPY_BOX_DROP_CHANCE = 0.4
HAPPY_BOXES_BACK = 10

# Original SceneItem IDs from MapTemplate 80/81:
# 400..404 = 5, 10, 20, 30, 40 score cards
# 423/427/429/431/433 = lucky wheel outcomes (+40 / +20 / -5 / heal / hazard blast)
# 435 = medkit, 436 = shield
SCORE_CARD_VALUES = {
    400: 5,
    401: 10,
    402: 20,
    403: 30,
    404: 40,
}
LUCKY_WHEEL_TEMPLATES = (423, 427, 429, 431, 433)
DROP_TABLE = (
    (400, 28),
    (401, 24),
    (402, 14),
    (403, 8),
    (404, 4),
    (423, 3),
    (427, 4),
    (429, 3),
    (431, 4),
    (433, 2),
    (435, 3),
    (436, 3),
)


def _weighted_drop(rng) -> int:
    total = sum(w for _, w in DROP_TABLE)
    pick = rng.uniform(0, total)
    acc = 0.0
    for tmpl, weight in DROP_TABLE:
        acc += weight
        if pick <= acc:
            return tmpl
    return 400


def is_happy_enemy(arena, actor, target) -> bool:
    """In Happy Mode, all tanks compete individually (FFA) regardless of room camp."""
    if getattr(arena, "entertainment_mode", None) != "happy":
        return actor.camp != target.camp
    if target is actor:
        return False
    if target.info.get("npc_template"):
        return True
    return True


def rank_order(arena) -> list[int]:
    """Return tank actor IDs ordered 1st..Nth by (-score, -kills, deaths, actor_id)."""
    pk = arena.pk or {}
    scores = pk.get("happy_scores", {})
    stats = pk.get("stats", {})
    tanks = [aid for aid in stats if aid in arena.actors]
    tanks.sort(
        key=lambda aid: (
            -int(scores.get(aid, 0)),
            -int(stats[aid][1]),
            int(stats[aid][0]),
            aid,
        )
    )
    return tanks


def sync_rank_stats(arena) -> None:
    pk = arena.pk
    if not pk:
        return
    scores = pk.setdefault("happy_scores", {})
    order = rank_order(arena)
    ranks = pk.setdefault("happy_ranks", {})
    for idx, aid in enumerate(order, start=1):
        ranks[aid] = idx
        if aid in pk["stats"]:
            pk["stats"][aid][18] = int(scores.get(aid, 0))
            pk["stats"][aid][19] = idx


def placements(arena) -> list[dict]:
    """Return ordered leaderboard rows for HUD and settlement."""
    pk = arena.pk or {}
    scores = pk.get("happy_scores", {})
    stats = pk.get("stats", {})
    rows = []
    for idx, aid in enumerate(rank_order(arena), start=1):
        actor = arena.actors.get(aid)
        if not actor:
            continue
        rows.append({
            "rank": idx,
            "actorId": aid,
            "accountId": int(actor.info["acct_id"]),
            "name": actor.info.get("name", ""),
            "tankId": int(actor.info["tank_id"]),
            "score": int(scores.get(aid, 0)),
            "kills": int(stats[aid][1]),
            "deaths": int(stats[aid][0]),
            "human": bool(actor.info.get("human", aid == 1)),
        })
    return rows


def initialize(arena, now: int) -> None:
    tanks = {
        a.id: 0
        for a in arena.actors.values()
        if not a.info.get("npc_template")
    }
    arena.pk = {
        "begin": now,
        "end": now + HAPPY_DURATION_SEC * 1000,
        "finished": False,
        "winner": 0,
        "scores": {1: 0, 2: 0},
        "stats": {aid: [0] * 21 for aid in tanks},
        "happy_mode": True,
        "happy_scores": dict(tanks),
        "happy_ranks": {aid: idx for idx, aid in enumerate(sorted(tanks), start=1)},
        "drops": {},
        "happy_air_drop_at": now + HAPPY_AIR_DROP_INTERVAL_MS,
        "happy_box_respawn_at": now + HAPPY_BOX_RESPAWN_INTERVAL_MS,
    }
    sync_rank_stats(arena)
    arena.bot_brains = {}


def _spawn_drop(arena, template: int, pos: tuple[int, int], now: int) -> list:
    drops = arena.pk.setdefault("drops", {})
    packets: list = []
    if len(drops) >= HAPPY_MAX_DROPS:
        oldest = min(drops.values(), key=lambda item: item.get("spawned_at", 0))
        del drops[oldest["id"]]
        packets.append(scene(removed=(struct.pack("<I", oldest["id"]),)))
    item = {
        "id": arena.new_id(4),
        "template": int(template),
        "pos": (round(pos[0]), round(pos[1])),
        "spawned_at": now,
        "expires_at": now + 35000,
    }
    drops[item["id"]] = item
    packets.append(item_packet(arena, item))
    return packets


def on_box_destroyed(arena, box, killer, now: int) -> list:
    if not arena.pk or arena.pk["finished"] or not box.info.get("map_object"):
        return []
    if arena.rng.random() >= HAPPY_BOX_DROP_CHANCE:
        return []
    tmpl = _weighted_drop(arena.rng)
    return _spawn_drop(arena, tmpl, box.position, now)


def _add_score(arena, actor_id: int, delta: int) -> None:
    pk = arena.pk
    if not pk:
        return
    scores = pk.setdefault("happy_scores", {})
    scores[actor_id] = max(0, int(scores.get(actor_id, 0)) + int(delta))
    sync_rank_stats(arena)


def on_pickup(arena, actor, item: dict, now: int) -> list | None:
    """Handle Happy Mode score cards, lucky wheels, medkits, and shields.

    Returns packet list if consumed, or None if not a Happy pickup.
    """
    tmpl = int(item["template"])
    packets: list = []
    score_changed = False
    if tmpl in SCORE_CARD_VALUES:
        _add_score(arena, actor.id, SCORE_CARD_VALUES[tmpl])
        score_changed = True
    elif tmpl == 423:
        _add_score(arena, actor.id, 40)
        score_changed = True
    elif tmpl == 427:
        _add_score(arena, actor.id, 20)
        score_changed = True
    elif tmpl == 429:
        _add_score(arena, actor.id, -5)
        score_changed = True
    elif tmpl == 431:
        packets.extend(actor.restore_hp(actor.max_hp * D("0.35"), now))
        _add_score(arena, actor.id, 10)
        score_changed = True
    elif tmpl == 433:
        # Lucky hazard blast: lose 20% current/max HP (non-lethal floor 1 HP)
        floor_hp = max(D(1), actor.hp - actor.max_hp * D("0.20"))
        packets.extend(actor.commit_hp(floor_hp, now))
        return packets
    elif tmpl == 435:
        if actor.hp >= actor.max_hp:
            return None
        packets.extend(actor.restore_hp(actor.max_hp * D("0.30"), now))
        return packets
    elif tmpl == 436:
        packets.extend(actor.add_shield(30101, actor.max_hp * D("0.25"), now, duration=8000))
        return packets
    else:
        return None
    if score_changed:
        from bangbang.gameplay.modes.pvp.pk_rules import score_packets
        packets.extend(score_packets(arena))
    return packets


def on_tank_death(arena, victim, killer, now: int) -> list:
    pk = arena.pk
    if not pk or pk["finished"] or victim.info.get("npc_template"):
        return []
    if victim.id in pk["stats"]:
        pk["stats"][victim.id][0] += 1

    packets: list = []
    streaks = pk.setdefault("streaks", {})
    streaks.pop(victim.id, None)
    chains = pk.setdefault("multi", {})
    if killer and killer is not victim and killer.id in pk["stats"]:
        ranks = pk.get("happy_ranks", {})
        killer_rank = int(ranks.get(killer.id, len(ranks) or 1))
        victim_rank = int(ranks.get(victim.id, len(ranks) or 1))
        pk["stats"][killer.id][1] += 1
        pk["stats"][killer.id][2] += 1
        streak = streaks[killer.id] = streaks.get(killer.id, 0) + 1
        old = chains.get(killer.id, {})
        multi = old.get("count", 0) + 1 if now - old.get("kill_at", 0) <= 10000 else 1
        chains[killer.id] = dict(count=multi, kill_at=now)
        first = int(not pk.get("first_blood", False))
        pk["first_blood"] = True
        if hasattr(arena, "_quest_metrics"):
            qm = arena._quest_metrics.setdefault(killer.id, {})
            qm["max_multikill"] = max(qm.get("max_multikill", 0), multi)
            qm["max_streak"] = max(qm.get("max_streak", 0), streak)
            if first and getattr(arena, "_quest_first_blood", None) is None:
                arena._quest_first_blood = killer.id
            if arena._quest_last_killer.get(killer.id) == victim.id:
                qm["revenge_count"] = qm.get("revenge_count", 0) + 1
            arena._quest_last_killer[victim.id] = killer.id

        # Rule #1: killing a higher-ranked player grants bonus score.
        base_pts = 10
        rank_diff = max(0, killer_rank - victim_rank)
        higher_rank_bonus = min(30, rank_diff * 5)
        crown_bonus = 10 if victim_rank == 1 else 0
        _add_score(arena, killer.id, base_pts + higher_rank_bonus + crown_bonus)

        skill = int(killer.info.get("tank_id") or 10000019)
        vx, vy = victim.position_at(now)
        packets.append((
            1566,
            struct.pack("<IIIhhBBBBH", killer.id, victim.id, skill, round(vx), round(vy), 1, 1, 0, 0, 0),
        ))

    # Drop a 10-point score card at the fallen tank's position.
    chains.pop(victim.id, None)
    packets.extend(_spawn_drop(arena, 401, victim.position_at(now), now))
    sync_rank_stats(arena)
    return packets


def safest_respawn(arena, actor, now: int) -> tuple[int, int]:
    """Pick spawn farthest from living enemy tanks to avoid spawn-camping in FFA."""
    candidates = []
    for side in ("1", "2"):
        candidates.extend(tuple(p) for p in arena.geometry.data["respawns"][side])
    living = [
        a.position_at(now)
        for a in arena.actors.values()
        if a is not actor and a.alive and not a.info.get("npc_template")
    ]
    if not living:
        return tuple(arena.geometry.spawn(actor.camp, actor.info.get("spawn_index", 0), respawn=True))
    return max(candidates, key=lambda pt: min(math.dist(pt, enemy) for enemy in living))


def _respawn_boxes(arena, now: int) -> list:
    packets: list = []
    tanks = [a.position_at(now) for a in arena.actors.values() if a.alive and not a.info.get("npc_template")]
    gone = []
    for definition in arena.geometry.data.get("npcs", ()):
        ident = (3 << 26) | definition["instance"]
        existing = arena.actors.get(ident)
        if existing and not existing.alive:
            # Never on or right beside a tank: it would be stuck inside the box.
            l, t, r, b = existing.map_rect
            if all(x < l - 72 or x > r + 72 or y < t - 72 or y > b + 72 for x, y in tanks):
                gone.append((ident, definition))
    revived = arena.rng.sample(gone, min(HAPPY_BOXES_BACK, len(gone)))
    for ident, definition in revived:
        obj = MapObject(arena, definition)
        arena.actors[ident] = obj
        packets.append(obj.snapshot(now))
    if revived:
        rebuild_geometry(arena)
    return packets


def tick(arena, now: int) -> list:
    pk = arena.pk
    if not pk or pk["finished"]:
        return []
    packets: list = []

    if now >= pk.get("happy_air_drop_at", 0):
        # Most item points lie under boxes, so use only the spots a tank can reach right now.
        points = [*arena.geometry.data["air_drops"], *(p for side in arena.geometry.data["respawns"].values() for p in side)]
        spots = [p for p in points if arena.geometry.can_walk_to(tuple(p))]
        arena.rng.shuffle(spots)
        for pos in spots[:HAPPY_AIR_DROP_COUNT]:
            packets.extend(_spawn_drop(arena, _weighted_drop(arena.rng), tuple(pos), now))
        pk["happy_air_drop_at"] = now + HAPPY_AIR_DROP_INTERVAL_MS

    if now >= pk.get("happy_box_respawn_at", 0):
        packets.extend(_respawn_boxes(arena, now))
        pk["happy_box_respawn_at"] = now + HAPPY_BOX_RESPAWN_INTERVAL_MS

    if now >= pk["end"]:
        packets.extend(finish(arena, now))
    return packets


def finish(arena, now: int) -> list:
    pk = arena.pk
    if not pk or pk["finished"]:
        return []
    sync_rank_stats(arena)
    board = placements(arena)
    pk["happy_leaderboard"] = board
    top_actor_id = board[0]["actorId"] if board else None
    top_camp = arena.actors[top_actor_id].camp if top_actor_id in arena.actors else 1
    pk["winner"] = top_camp
    pk["finished"] = True
    pk["elapsed"] = max(0, min((pk["end"] - pk["begin"]) // 1000, (now - pk["begin"]) // 1000))
    for actor in arena.actors.values():
        actor.position = actor.position_at(now)
        actor.motion = None
    arena.pending.clear()
    from bangbang.gameplay.modes.pvp.pk_rules import settlement
    return [settlement(arena)]
