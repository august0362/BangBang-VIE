"""Data-driven in-match battle quests from BattleQuestTemplate_table.xml (S60012)."""
from __future__ import annotations

from functools import lru_cache
import json
import struct

from bangbang.engine.combat_math import D
from bangbang.gameplay.maps.quicksand_map import notice
from bangbang.persistence import storage, template_repo

BATTLE_QUEST_PACKET = 60012
ELIGIBLE_MAPS = frozenset((1, 12, 170))
TEAM_CDR_BUFF_ID = 10402012
TEAM_CDR_FRACTION = D('0.30')
TEAM_CDR_DURATION_MS = 60_000
_ZERO = D(0)


def _num(val, default=0) -> int:
    if val in (None, ''):
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


@lru_cache(maxsize=8)
def _templates_by_map_cached(db_key: str) -> dict[int, tuple[dict, ...]]:
    try:
        rows = template_repo._rows('BattleQuestTemplate_table.xml', db_key)
    except ValueError:
        return {}

    by_map: dict[int, list[dict]] = {}
    for r in rows:
        qt = _num(r.get('nQuestType'), -1) if r.get('nQuestType') not in (None, '') else None
        mid = _num(r.get('nMapId'), 0)
        if qt != 1 or mid not in ELIGIBLE_MAPS:
            continue
        entry = {
            'quest_id': _num(r.get('nQuestId')),
            'map_id': mid,
            'rand_rate': max(1, _num(r.get('nRandRate'), 100)),
            'check_types': {
                1: _num(r.get('nCheckTypeA'), 0),
                2: _num(r.get('nCheckTypeB'), 0),
            },
            'check_params': {
                1: _num(r.get('nCheckParamA'), 0) or None,
                2: _num(r.get('nCheckParamB'), 0) or None,
            },
            'targets': {
                1: max(1, _num(r.get('nCheckCountA'), 1)),
                2: max(1, _num(r.get('nCheckCountB'), 1)),
            },
            'time_limit_ms': {
                1: max(0, _num(r.get('nCheckTimeA'), 0)) * 1000,
                2: max(0, _num(r.get('nCheckTimeB'), 0)) * 1000,
            },
            'titles': {
                1: str(r.get('szTitleA') or ''),
                2: str(r.get('szTitleB') or ''),
            },
            'descs': {
                1: str(r.get('szQuestDescA') or ''),
                2: str(r.get('szQuestDescB') or ''),
            },
            'award_type': _num(r.get('nAwardType'), 0),
            'award_params': {
                1: _num(r.get('nAwardParamA'), 0),
                2: _num(r.get('nAwardParamB'), 0),
            },
            'award_desc': str(r.get('szAwardDesc') or ''),
        }
        by_map.setdefault(mid, []).append(entry)
    return {m: tuple(items) for m, items in by_map.items()}


def templates_for_map(map_id: int) -> tuple[dict, ...]:
    """Return cached team battle quest templates for an eligible map (zero DB I/O after first load)."""
    return _templates_by_map_cached(str(storage.database_path())).get(int(map_id), ())


def clear_cache() -> None:
    _templates_by_map_cached.cache_clear()


template_repo.add_cache_listener(clear_cache)


def _select_template(arena, pool: tuple[dict, ...]) -> dict | None:
    if not pool:
        return None
    forced = (arena.state.get('battle') or {}).get('forced_battle_quest_id')
    if forced is not None:
        match = next((t for t in pool if t['quest_id'] == int(forced)), None)
        if match is not None:
            return match
    weights = [t['rand_rate'] for t in pool]
    return arena.rng.choices(pool, weights=weights, k=1)[0]


def install(arena) -> None:
    """Select and attach one battle quest onto arena.pk using deterministic arena.rng."""
    if arena.pk is None or getattr(arena, 'tank_test', False):
        return
    if arena.geometry.id not in ELIGIBLE_MAPS:
        return
    pool = templates_for_map(arena.geometry.id)
    tmpl = _select_template(arena, pool)
    if tmpl is None:
        return
    start_at = int(arena.pk.get('intro_until') or arena.pk['begin'])
    limit_ms = max(tmpl['time_limit_ms'][1], tmpl['time_limit_ms'][2])
    due_at = (start_at + limit_ms) if limit_ms > 0 else 0
    arena.pk['battle_quest'] = {
        'quest_id': tmpl['quest_id'],
        'map_id': tmpl['map_id'],
        'status': 'pending',
        'winner': 0,
        'announced': False,
        'progress': {1: 0, 2: 0},
        'targets': dict(tmpl['targets']),
        'check_types': dict(tmpl['check_types']),
        'check_params': dict(tmpl['check_params']),
        'start_at': start_at,
        'battle_quest_due_at': due_at,
        'award_type': tmpl['award_type'],
        'award_params': dict(tmpl['award_params']),
        'titles': dict(tmpl['titles']),
        'descs': dict(tmpl['descs']),
        'award_desc': tmpl['award_desc'],
    }


def packet(arena, now: int | None = None) -> tuple[int, bytes] | None:
    pk = getattr(arena, 'pk', None)
    bq = pk.get('battle_quest') if pk else None
    if not bq:
        return None
    sim_now = arena.clock() if now is None else int(now)
    due_at = int(bq.get('battle_quest_due_at') or 0)
    remaining_ms = max(0, due_at - sim_now) if due_at > 0 and bq['status'] in ('pending', 'active') else 0
    buff = pk.get('battle_quest_buff')
    buff_rem_ms = max(0, int(buff['battle_quest_buff_until']) - sim_now) if buff and sim_now < int(buff['battle_quest_buff_until']) else 0
    payload = json.dumps({
        'quest_id': bq['quest_id'],
        'map_id': bq['map_id'],
        'status': bq['status'],
        'winner': bq['winner'],
        'progress': {'1': bq['progress'][1], '2': bq['progress'][2]},
        'targets': {'1': bq['targets'][1], '2': bq['targets'][2]},
        'titles': {'1': bq['titles'][1], '2': bq['titles'][2]},
        'descs': {'1': bq['descs'][1], '2': bq['descs'][2]},
        'award_type': bq['award_type'],
        'award_desc': bq['award_desc'],
        'remaining_ms': remaining_ms,
        'has_timer': due_at > 0,
        'buff_camp': buff['camp'] if buff_rem_ms > 0 else 0,
        'buff_remaining_ms': buff_rem_ms,
    }, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return BATTLE_QUEST_PACKET, struct.pack('<H', len(payload)) + payload


def cdr_bonus(arena, camp: int, now: int | None = None):
    pk = getattr(arena, 'pk', None)
    buff = pk.get('battle_quest_buff') if pk else None
    if not buff or buff.get('camp') != camp:
        return _ZERO
    sim_now = arena.clock() if now is None else int(now)
    if sim_now >= int(buff.get('battle_quest_buff_until', 0)):
        return _ZERO
    return TEAM_CDR_FRACTION


def _complete(arena, winner_camp: int, now: int) -> list[tuple[int, bytes]]:
    pk = arena.pk
    bq = pk.get('battle_quest')
    if not bq or bq['status'] in ('completed', 'expired'):
        return []
    bq['status'] = 'completed'
    bq['winner'] = int(winner_camp)
    packets: list[tuple[int, bytes]] = []
    camp_name = 'xanh' if winner_camp == 1 else 'đỏ'

    if bq['award_type'] == 3:
        gain = int(bq['award_params'].get(winner_camp, 0))
        if gain > 0:
            if arena.geometry.id == 170:
                from bangbang.gameplay.modes.pvp.occupy_rules import WIN_SCORE
                pk['scores'][winner_camp] = min(WIN_SCORE, pk['scores'][winner_camp] + gain)
            else:
                pk['scores'][winner_camp] += gain
            from bangbang.gameplay.modes.pvp.pk_rules import score_packets, finish
            packets.extend(score_packets(arena))
            win_limit = 1000 if arena.geometry.id == 170 else 25
            if not pk['finished'] and pk['scores'][winner_camp] >= win_limit:
                packets.extend(finish(arena, now))
    elif bq['award_type'] == 1:
        pk['battle_quest_buff'] = {
            'camp': int(winner_camp),
            'cdr': '0.30',
            'battle_quest_buff_until': int(now) + TEAM_CDR_DURATION_MS,
        }

    pkt = packet(arena, now)
    if pkt is not None:
        packets.append(pkt)
    title = bq['titles'].get(winner_camp, '')
    packets.append(notice(f'Phe {camp_name} hoàn thành nhiệm vụ chiến trường "{title}": {bq["award_desc"]}!'))
    return packets


def _expire(arena, now: int) -> list[tuple[int, bytes]]:
    bq = arena.pk.get('battle_quest')
    if not bq or bq['status'] in ('completed', 'expired'):
        return []
    bq['status'] = 'expired'
    bq['winner'] = 0
    packets: list[tuple[int, bytes]] = []
    pkt = packet(arena, now)
    if pkt is not None:
        packets.append(pkt)
    packets.append(notice(f'Nhiệm vụ chiến trường "{bq["titles"][1]}" đã hết thời gian!'))
    return packets


def tick(arena, now: int) -> list[tuple[int, bytes]]:
    pk = getattr(arena, 'pk', None)
    if not pk or pk.get('finished'):
        return []
    buff = pk.get('battle_quest_buff')
    if buff and now >= int(buff.get('battle_quest_buff_until', 0)):
        pk.pop('battle_quest_buff', None)

    bq = pk.get('battle_quest')
    if not bq or now < pk.get('intro_until', 0):
        return []

    packets: list[tuple[int, bytes]] = []
    if bq['status'] == 'pending':
        bq['status'] = 'active'
    if not bq['announced']:
        bq['announced'] = True
        pkt = packet(arena, now)
        if pkt is not None:
            packets.append(pkt)
        packets.append(notice(f'Nhiệm vụ chiến trường: {bq["descs"][1]} ({bq["award_desc"]})'))

    if bq['status'] != 'active':
        return packets

    due_at = int(bq.get('battle_quest_due_at') or 0)
    if due_at > 0 and now >= due_at:
        # Check asymmetric defense win (ct=33 survives until timer expires).
        for camp in (1, 2):
            if bq['check_types'][camp] == 33:
                return packets + _complete(arena, camp, now)
        return packets + _expire(arena, now)
    return packets


def on_score_change(arena, now: int) -> list[tuple[int, bytes]]:
    pk = getattr(arena, 'pk', None)
    bq = pk.get('battle_quest') if pk else None
    if not pk or pk.get('finished') or not bq or bq['status'] != 'active':
        return []
    changed = False
    for camp in (1, 2):
        ct = bq['check_types'][camp]
        if ct in (31, 35):
            score = int(pk['scores'].get(camp, 0))
            tgt = int(bq['targets'][camp])
            new_p = min(tgt, max(0, score))
            if bq['progress'][camp] != new_p:
                bq['progress'][camp] = new_p
                changed = True
            if score >= tgt:
                return _complete(arena, camp, now)
    if changed:
        pkt = packet(arena, now)
        return [pkt] if pkt is not None else []
    return []


def on_flag_capture(arena, camp: int, now: int) -> list[tuple[int, bytes]]:
    pk = getattr(arena, 'pk', None)
    bq = pk.get('battle_quest') if pk else None
    if not pk or pk.get('finished') or not bq or bq['status'] != 'active':
        return []
    ct = bq['check_types'].get(camp)
    packets: list[tuple[int, bytes]] = []
    if ct == 34:
        bq['progress'][camp] = min(bq['targets'][camp], bq['progress'][camp] + 1)
        if bq['progress'][camp] >= bq['targets'][camp]:
            return _complete(arena, camp, now)
        pkt = packet(arena, now)
        if pkt is not None:
            packets.append(pkt)
    if ct == 39 or 39 in bq['check_types'].values():
        flags = pk.get('flags') or []
        owners = {f['camp'] for f in flags}
        needed = bq['check_params'].get(camp) or 3
        if len(flags) >= needed and owners == {camp}:
            bq['progress'][camp] = 1
            return _complete(arena, camp, now)
    return packets


def on_death(arena, victim, killer, now: int) -> list[tuple[int, bytes]]:
    pk = getattr(arena, 'pk', None)
    bq = pk.get('battle_quest') if pk else None
    if not pk or pk.get('finished') or not bq or bq['status'] != 'active':
        return []
    if killer is None or killer.camp not in (1, 2) or victim.camp == killer.camp:
        return []

    camp = killer.camp
    ct = bq['check_types'].get(camp)
    param = bq['check_params'].get(camp)
    is_npc = bool(victim.info.get('npc_template'))
    npc_tmpl = int(victim.info.get('npc_template') or victim.info.get('template') or 0) if is_npc else 0

    matched = False
    if ct == 32 and not is_npc:
        matched = True
    elif ct == 40 and victim.info.get('chieftain'):
        matched = True
    elif ct in (37, 38) and is_npc and param and npc_tmpl == param:
        matched = True

    if not matched:
        return []

    bq['progress'][camp] = min(bq['targets'][camp], bq['progress'][camp] + 1)
    # Mirror attacker progress on defender's counter for asymmetric ct=33/40 so UI shows threat.
    other = 3 - camp
    if bq['check_types'].get(other) == 33:
        bq['progress'][other] = bq['progress'][camp]
    if bq['progress'][camp] >= bq['targets'][camp]:
        return _complete(arena, camp, now)
    pkt = packet(arena, now)
    return [pkt] if pkt is not None else []
