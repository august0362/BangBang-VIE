"""M14 compatibility adapter delegating authoritative settlement persistence to match_settlement_contract."""
from __future__ import annotations

from dataclasses import dataclass, field
import time

from bangbang.persistence import storage
from bangbang.services import match_settlement_contract as _msc


@dataclass(frozen=True)
class MatchSettlementEvent:
    match_id: str
    profile_id: int
    mode_id: str  # 'happy' | 'fireball' | 'firepower' | 'clone' | 'pvp' | 'ranked' | 'base' | 'occupy' | 'pve' | 'entertainment' | 'world_boss'
    map_id: int
    result: str   # 'win' | 'loss' | 'draw'
    placement: int = 0
    completed_at: int = 0
    tank_id: int = 0
    stats: dict[str, int] = field(default_factory=dict)
    completed_at_ms: int = 0


def build_pvp_settlement_event(arena, actor, state, *, completed_at: int | None = None) -> MatchSettlementEvent:
    """Build a MatchSettlementEvent from an authoritative PvP/Entertainment BattleArena settlement."""
    pk = arena.pk or {}
    battle = state.get('battle') or {}
    room = state.get('room') or {}
    map_id = int(arena.geometry.id)
    ent_mode = getattr(arena, 'entertainment_mode', None) or room.get('entertainment_mode') or battle.get('entertainment_mode')
    mode_id = _msc.normalize_mode_id(
        room.get('mode_key'),
        map_id=map_id,
        ranked=bool(room.get('ranked')),
        entertainment_mode=ent_mode,
    )

    winner = int(pk.get('winner', 0))
    if winner == 0:
        result = 'draw'
    elif winner == actor.camp:
        result = 'win'
    else:
        result = 'loss'

    profile_id = int(actor.info.get('acct_id') or state.get('char_id') or storage.profile_id())
    placement = 1 if result == 'win' else 2
    if mode_id == 'happy':
        from bangbang.gameplay.modes.entertainment.happy_mode import placements as happy_placements
        for row in happy_placements(arena):
            if int(row['accountId']) == profile_id:
                placement = int(row['rank'])
                break
        result = 'win' if placement == 1 else 'loss'

    match_uuid = str(battle.get('match_uuid') or f'local-pk-{arena.scene_id}')
    completed_sec = int(completed_at if completed_at is not None else time.time())
    stats = _msc.extract_combat_stats(arena, profile_id, player=actor, result=result, map_id=map_id)
    return MatchSettlementEvent(
        match_id=match_uuid,
        profile_id=profile_id,
        mode_id=mode_id,
        map_id=map_id,
        result=result,
        placement=placement,
        completed_at=completed_sec,
        tank_id=int(actor.info.get('tank_id') or state.get('tank_id') or 0),
        stats=stats,
        completed_at_ms=completed_sec * 1000,
    )


def build_pve_settlement_event(arena, actor, state, *, completed_at: int | None = None) -> MatchSettlementEvent:
    """Build a MatchSettlementEvent from an authoritative PvE completion."""
    battle = state.get('battle') or {}
    room = state.get('room') or {}
    req_map = int(room.get('pve_requested_map_id') or arena.geometry.id)
    won = bool(arena.pk and arena.pk.get('winner') == 1)
    match_uuid = str(battle.get('match_uuid') or f'pve-{arena.scene_id}-{int(time.time() * 1000)}')
    completed_sec = int(completed_at if completed_at is not None else time.time())
    return MatchSettlementEvent(
        match_id=match_uuid,
        profile_id=int(state.get('char_id') or storage.profile_id()),
        mode_id='pve',
        map_id=req_map,
        result='win' if won else 'loss',
        placement=1 if won else 2,
        completed_at=completed_sec,
        tank_id=int(actor.info.get('tank_id') or state.get('tank_id') or 0) if actor else int(state.get('tank_id') or 0),
        stats={},
        completed_at_ms=completed_sec * 1000,
    )


def to_settlement_record(event: MatchSettlementEvent | _msc.MatchSettlementRecord) -> _msc.MatchSettlementRecord:
    if isinstance(event, _msc.MatchSettlementRecord):
        return event
    completed_ms = int(
        getattr(event, 'completed_at_ms', 0)
        or (int(event.completed_at) * 1000 if getattr(event, 'completed_at', 0) else int(time.time() * 1000))
    )
    mode_id = _msc.normalize_mode_id(event.mode_id, map_id=int(event.map_id))
    placement = int(event.placement or (1 if event.result == 'win' else 2))
    return _msc.MatchSettlementRecord(
        match_id=str(event.match_id),
        profile_id=int(event.profile_id),
        mode_id=mode_id,
        map_id=int(event.map_id),
        result=str(event.result or 'draw'),
        placement=placement,
        stats=dict(event.stats or {}),
        completed_at_ms=completed_ms,
        tank_id=int(getattr(event, 'tank_id', 0) or 0),
    )


def record_match_settlement(db, event: MatchSettlementEvent | _msc.MatchSettlementRecord) -> dict:
    """Idempotently record a match settlement through the unified settlement contract."""
    rec = to_settlement_record(event)
    _, applied = _msc.record_settlement_record(db, rec, apply_quests=True)
    return {'applied': applied, 'duplicate': not applied}


def record_account_action(
    db,
    profile_id: int,
    action: str,
    *,
    amount: int = 1,
    target_id: int = 0,
    meta: dict | None = None,
    now: int | None = None,
) -> dict:
    """Record a server-authoritative account/inventory/UI action for quests."""
    from bangbang.services import quest_service
    return quest_service.ingest_account_action(
        db, int(profile_id), action, amount=int(amount), target_id=int(target_id), meta=meta, now=now,
    )
