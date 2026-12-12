"""Unified authoritative match settlement contract across M14 (Quests) and M15 (Entertainment)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import time
from typing import Any, Callable, Iterable

from bangbang.persistence import storage

ENTERTAINMENT_MODES = frozenset({"happy", "fireball", "firepower", "clone"})
BASE_MAP_IDS = frozenset({12, 14, 50, 169})
OCCUPY_MAP_IDS = frozenset({7, 9, 10, 37, 170})
VALID_RESULTS = frozenset({"win", "loss", "draw"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS match_settlement_events_v1 (
    match_id TEXT NOT NULL,
    profile_id INTEGER NOT NULL,
    mode_id TEXT NOT NULL,
    map_id INTEGER NOT NULL,
    result TEXT NOT NULL,
    placement INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    completed_at_ms INTEGER NOT NULL,
    PRIMARY KEY(match_id, profile_id)
)
"""

_LISTENERS: list[Callable[[dict[str, Any]], None]] = []


@dataclass(frozen=True)
class MatchSettlementRecord:
    match_id: str
    profile_id: int
    mode_id: str
    map_id: int
    result: str
    placement: int
    stats: dict[str, int]
    completed_at_ms: int
    tank_id: int = 0

    @property
    def completed_at(self) -> int:
        return int(self.completed_at_ms // 1000) if self.completed_at_ms else 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_entertainment_mode(mode_id: str | None) -> bool:
    return str(mode_id or "").strip().lower() in (ENTERTAINMENT_MODES | {"entertainment"})


def normalize_mode_id(
    mode_id: str | None,
    *,
    map_id: int = 0,
    ranked: bool = False,
    entertainment_mode: str | None = None,
) -> str:
    ent = str(entertainment_mode or "").strip().lower()
    if ent in ENTERTAINMENT_MODES:
        return ent
    raw = str(mode_id or "").strip().lower()
    if raw in ENTERTAINMENT_MODES or raw == "entertainment":
        return raw
    if raw in ("happy_farm", "happy_christmas"):
        return "happy"
    if raw in ("fireball_lava",):
        return "fireball"
    if int(map_id or 0) in (80, 81):
        return "happy"
    if int(map_id or 0) == 130:
        return "fireball"
    if ranked or raw == "ranked":
        return "ranked"
    if raw in ("pve", "world_boss"):
        return raw
    if raw == "base" or raw.startswith("base_") or int(map_id or 0) in BASE_MAP_IDS:
        return "base"
    if raw == "occupy" or raw.startswith("occupy_") or int(map_id or 0) in OCCUPY_MAP_IDS:
        return "occupy"
    return "pvp"


def ensure_schema(db) -> None:
    db.execute(_SCHEMA)


def initialize() -> None:
    with storage.connection(write=True) as db:
        ensure_schema(db)


def register_settlement_listener(callback: Callable[[dict[str, Any]], None]) -> None:
    if callback not in _LISTENERS:
        _LISTENERS.append(callback)


def unregister_settlement_listener(callback: Callable[[dict[str, Any]], None]) -> None:
    if callback in _LISTENERS:
        _LISTENERS.remove(callback)


def _resolve_actor(arena, profile_id: int, player=None):
    if player is not None:
        return player
    actors = getattr(arena, "actors", None) or {}
    for a in actors.values():
        if not a.info.get("npc_template") and int(a.info.get("acct_id") or 0) == int(profile_id):
            return a
    return getattr(arena, "player", None)


def _extract_mode_id(state: dict[str, Any], arena, summary: dict[str, Any] | None = None) -> str:
    room = state.get("room") or {}
    battle = state.get("battle") or {}
    ent = (
        (summary or {}).get("entertainment_mode")
        or getattr(arena, "entertainment_mode", None)
        or room.get("entertainment_mode")
        or battle.get("entertainment_mode")
    )
    map_id = int((summary or {}).get("map_id") or getattr(getattr(arena, "geometry", None), "id", 0) or room.get("map_id") or 0)
    ranked = bool((summary or {}).get("ranked") if summary and "ranked" in summary else room.get("ranked"))
    mode_hint = room.get("mode_key")
    return normalize_mode_id(mode_hint, map_id=map_id, ranked=ranked, entertainment_mode=ent)


def _compute_medals_count(arena, actor, result: str, map_id: int) -> int:
    pk = getattr(arena, "pk", None) or {}
    all_stats = pk.get("stats") or {}
    if actor is None or not all_stats:
        return 0
    winner = int(pk.get("winner", 0))
    medals_count = 0
    if result == "win":
        winners = [i for i in all_stats if i in arena.actors and arena.actors[i].camp == winner]
        if winners:
            mvp = max(
                winners,
                key=lambda i: ((all_stats[i][1] + all_stats[i][3]) / max(1, all_stats[i][0]), all_stats[i][6], -i),
            )
            if mvp == actor.id:
                medals_count += 1
    for idx in (1, 3):
        cands = [i for i, s in all_stats.items() if s[idx] > 0]
        if cands:
            best_i = max(cands, key=lambda i: (all_stats[i][idx], all_stats[i][6], -i))
            if best_i == actor.id:
                medals_count += 1
    totals = pk.get("structure_damage", {}) if map_id in BASE_MAP_IDS else {}
    if totals:
        dest = max(
            (i for i in all_stats if totals.get(i, 0) > 0),
            key=lambda i: (totals[i], all_stats[i][6], -i),
            default=None,
        )
        if dest == actor.id:
            medals_count += 1
    return medals_count


def extract_combat_stats(arena, profile_id: int, *, player=None, result: str = "draw", map_id: int = 0) -> dict[str, int]:
    pk = getattr(arena, "pk", None) or {}
    actor = _resolve_actor(arena, profile_id, player=player)
    row = (pk.get("stats") or {}).get(actor.id) if actor else None
    raw = row if row and len(row) >= 20 else [0] * 21
    metrics = (getattr(arena, "_quest_metrics", None) or {}).get(actor.id) or {} if actor else {}
    first_blood_id = getattr(arena, "_quest_first_blood", None)
    dmg_dealt = int(raw[6])
    return {
        "kills": int(raw[1]),
        "deaths": int(raw[0]),
        "assists": int(raw[3]),
        "damage_dealt": dmg_dealt,
        "damage": dmg_dealt,
        "damage_taken": int(raw[13]),
        "score": int(raw[18]),
        "max_multikill": int(metrics.get("max_multikill", 0)),
        "max_streak": int(metrics.get("max_streak", 0)),
        "first_blood": 1 if (actor is not None and first_blood_id == actor.id) else 0,
        "cc_count": int(metrics.get("cc_count", 0)),
        "revenge_count": int(metrics.get("revenge_count", 0)),
        "turret_kills": int(metrics.get("turret_kills", 0)),
        "repair_box_kills": int(metrics.get("repair_box_kills", 0)),
        "flag_captures": int(metrics.get("flag_captures", 0)),
        "shield_gains": int(metrics.get("shield_gains", 0)),
        "medals_count": _compute_medals_count(arena, actor, result, map_id),
    }


def _normalize_result(value: str | None) -> str:
    res = str(value or "draw").strip().lower()
    return res if res in VALID_RESULTS else "draw"


def record_settlement_record(
    db,
    rec: MatchSettlementRecord,
    *,
    apply_quests: bool = True,
) -> tuple[dict[str, Any], bool]:
    """Persist one idempotent settlement record and apply quests inside the SAME transaction."""
    own_tx = not db.in_transaction
    if own_tx:
        db.execute("BEGIN IMMEDIATE")
    try:
        ensure_schema(db)
        rec_dict = rec.to_dict()
        payload_json = json.dumps(rec_dict, ensure_ascii=False, separators=(",", ":"))
        cur = db.execute(
            "INSERT OR IGNORE INTO match_settlement_events_v1"
            "(match_id,profile_id,mode_id,map_id,result,placement,payload_json,completed_at_ms) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                rec.match_id,
                int(rec.profile_id),
                rec.mode_id,
                int(rec.map_id),
                rec.result,
                int(rec.placement),
                payload_json,
                int(rec.completed_at_ms),
            ),
        )
        if cur.rowcount == 0:
            row = db.execute(
                "SELECT payload_json FROM match_settlement_events_v1 WHERE match_id=? AND profile_id=?",
                (rec.match_id, int(rec.profile_id)),
            ).fetchone()
            existing = json.loads(row[0]) if row else rec_dict
            if own_tx:
                db.commit()
            return existing, False

        if apply_quests:
            from bangbang.services import quest_service
            quest_service.ingest_match_settlement(db, rec)

        if own_tx:
            db.commit()
            for cb in list(_LISTENERS):
                cb(rec_dict)
        return rec_dict, True
    except BaseException:
        if own_tx:
            db.rollback()
        raise


def build_settlement_record(
    state: dict[str, Any],
    arena,
    summary: dict[str, Any],
    *,
    player=None,
    now_ms: int | None = None,
) -> MatchSettlementRecord | None:
    battle = state.get("battle") or {}
    match_id = str(summary.get("match_uuid") or battle.get("match_uuid") or "")
    actor = _resolve_actor(arena, int(state.get("char_id") or 0), player=player)
    profile_id = int(
        (actor.info.get("acct_id") if actor else 0)
        or state.get("char_id")
        or 0
    )
    if not match_id or not profile_id:
        return None
    map_id = int(summary.get("map_id") or getattr(getattr(arena, "geometry", None), "id", 0) or 0)
    mode_id = _extract_mode_id(state, arena, summary)
    result = _normalize_result(summary.get("outcome"))
    placement = int(summary.get("placement") or (1 if result == "win" else 2))
    tank_id = int((actor.info.get("tank_id") if actor else 0) or state.get("tank_id") or 0)
    completed_ms = int(now_ms if now_ms is not None else (summary.get("ended_at") or time.time()) * 1000)
    stats = extract_combat_stats(arena, profile_id, player=actor, result=result, map_id=map_id)
    return MatchSettlementRecord(
        match_id=match_id,
        profile_id=profile_id,
        mode_id=mode_id,
        map_id=map_id,
        result=result,
        placement=placement,
        stats=stats,
        completed_at_ms=completed_ms,
        tank_id=tank_id,
    )


def record_settlement(
    db,
    state: dict[str, Any],
    arena,
    summary: dict[str, Any],
    *,
    player=None,
    now_ms: int | None = None,
    apply_quests: bool = True,
) -> dict[str, Any]:
    """Persist one idempotent settlement event per (match_id, profile_id) inside caller's transaction."""
    rec = build_settlement_record(state, arena, summary, player=player, now_ms=now_ms)
    if rec is None:
        return {}
    rec_dict, _ = record_settlement_record(db, rec, apply_quests=apply_quests)
    return rec_dict


def notify_committed(targets: int | Iterable[Any]) -> None:
    """Invoke live session quest notifications & settlement listeners strictly AFTER DB commit."""
    from bangbang.services import quest_service

    profile_ids: list[int] = []
    listener_records: list[dict[str, Any]] = []
    if isinstance(targets, int):
        items: Iterable[Any] = (targets,)
    elif isinstance(targets, dict) and ("profile_id" in targets or "match_id" in targets):
        items = (targets,)
    elif isinstance(targets, dict):
        items = [
            ((st.get("battle") or {}).get("_settlement_record") if isinstance(st, dict) else None) or pid
            for pid, st in targets.items()
        ]
    else:
        items = targets
    seen: set[int] = set()
    for item in items:
        if isinstance(item, dict):
            if item.get("match_id") and item.get("profile_id"):
                listener_records.append(item)
            pid = int(item.get("profile_id") or 0)
        else:
            pid = int(item or 0)
        if pid > 0 and pid not in seen:
            seen.add(pid)
            profile_ids.append(pid)
    for pid in profile_ids:
        quest_service.notify(pid)
    if listener_records:
        listeners = list(_LISTENERS)
        for rec in listener_records:
            for cb in listeners:
                cb(rec)


def list_settlement_events(db, profile_id: int, *, since_ms: int = 0) -> list[dict[str, Any]]:
    ensure_schema(db)
    rows = db.execute(
        "SELECT payload_json FROM match_settlement_events_v1 WHERE profile_id=? AND completed_at_ms>=? "
        "ORDER BY completed_at_ms ASC, match_id ASC",
        (int(profile_id), int(since_ms)),
    ).fetchall()
    return [json.loads(r[0]) for r in rows]
