"""M14 server-authoritative Account Quest & Achievement service (C60010/S60011)."""
from __future__ import annotations

from copy import deepcopy
import json
import logging
import queue
import re
import struct
import threading
import time
import uuid

from bangbang.gameplay.modes.pve import pve_catalog
from bangbang.persistence import storage
from bangbang.persistence.roster_policy import is_retired_tank
from bangbang.services import cosmetic_shop_service as cosmetic_shop
from bangbang.services import crystal_service, inventory_service, mail_rewards, pve_stamina, quest_templates, tank_cards
from bangbang.services.mail_rewards import RewardError
from bangbang.services.ranked_service import progress_packets
from bangbang.services import match_settlement_contract
from bangbang.services.quest_contract import MatchSettlementEvent

REQUEST = 60010
REPLY = 60011
VERSION = 1
MAX_REQUEST_BYTES = 2048
MAX_REPLY_BYTES = 60000

_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_GUARD = threading.Lock()
_SUBSCRIBERS: dict[int, list[queue.Queue]] = {}
_LOG = logging.getLogger(__name__)


class QuestError(ValueError):
    def __init__(self, code: str, message: str, details=None):
        super().__init__(message)
        self.code = code
        self.details = details

    def envelope(self) -> dict:
        out = {'code': self.code, 'message': str(self)}
        if self.details is not None:
            out['details'] = self.details
        return out


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def initialize() -> None:
    """Create additive M14 persistence tables without mutating existing player data."""
    with storage.connection(write=True) as db:
        ensure_schema(db)


def ensure_schema(db) -> None:
    db.execute(
        'CREATE TABLE IF NOT EXISTS quest_progress_v1 ('
        'profile_id INTEGER NOT NULL,'
        'quest_id INTEGER NOT NULL,'
        'cycle_key TEXT NOT NULL,'
        'state TEXT NOT NULL,'
        'progress INTEGER NOT NULL,'
        'target INTEGER NOT NULL,'
        'updated_at INTEGER NOT NULL,'
        'completed_at INTEGER,'
        'claimed_at INTEGER,'
        'claim_receipt TEXT,'
        'PRIMARY KEY(profile_id, quest_id, cycle_key))'
    )
    db.execute(
        'CREATE INDEX IF NOT EXISTS quest_progress_v1_profile '
        'ON quest_progress_v1(profile_id, cycle_key, state)'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS achievement_progress_v1 ('
        'profile_id INTEGER NOT NULL,'
        'achievement_id INTEGER NOT NULL,'
        'progress INTEGER NOT NULL,'
        'target INTEGER NOT NULL,'
        'completed_at INTEGER,'
        'claimed_at INTEGER,'
        'score_granted INTEGER NOT NULL DEFAULT 0,'
        'honor_id INTEGER,'
        'PRIMARY KEY(profile_id, achievement_id))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS quest_match_receipts_v1 ('
        'match_id TEXT NOT NULL,'
        'profile_id INTEGER NOT NULL,'
        'mode_id TEXT NOT NULL,'
        'map_id INTEGER NOT NULL,'
        'processed_at INTEGER NOT NULL,'
        'PRIMARY KEY(match_id, profile_id))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS quest_daily_state_v1 ('
        'profile_id INTEGER NOT NULL,'
        'day_key TEXT NOT NULL,'
        'fizz INTEGER NOT NULL DEFAULT 0,'
        'online_seconds INTEGER NOT NULL DEFAULT 0,'
        'last_heartbeat_at INTEGER,'
        'PRIMARY KEY(profile_id, day_key))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS quest_account_counters_v1 ('
        'profile_id INTEGER NOT NULL,'
        'counter_key TEXT NOT NULL,'
        'value INTEGER NOT NULL DEFAULT 0,'
        'updated_at INTEGER NOT NULL,'
        'PRIMARY KEY(profile_id, counter_key))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS quest_honors_v1 ('
        'profile_id INTEGER NOT NULL,'
        'honor_id INTEGER NOT NULL,'
        'unlocked_at INTEGER NOT NULL,'
        'PRIMARY KEY(profile_id, honor_id))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS quest_shown_honor_v1 ('
        'profile_id INTEGER PRIMARY KEY, honor_id INTEGER NOT NULL)'
    )


def _honor_name(cat, honor_id: int) -> str:
    return str((cat.honors.get(honor_id) or {}).get('szName') or f'Danh hiệu {honor_id}')


def shown_honor(db, profile_id: int) -> tuple[int, str]:
    row = db.execute(
        'SELECT honor_id FROM quest_shown_honor_v1 JOIN quest_honors_v1 USING(profile_id, honor_id) '
        'WHERE profile_id=?', (profile_id,),
    ).fetchone()
    if not row or not row[0]:
        return 0, ''
    return row[0], _honor_name(quest_templates.load_catalog(db), row[0])


def subscribe(profile_id: int) -> queue.Queue:
    inbox: queue.Queue = queue.Queue()
    with _GUARD:
        _SUBSCRIBERS.setdefault(int(profile_id), []).append(inbox)
    return inbox


def unsubscribe(profile_id: int, inbox: queue.Queue) -> None:
    with _GUARD:
        items = _SUBSCRIBERS.get(int(profile_id))
        if items and inbox in items:
            items.remove(inbox)
        if items is not None and not items:
            _SUBSCRIBERS.pop(int(profile_id), None)


def notify(profile_id: int) -> None:
    with _GUARD:
        targets = list(_SUBSCRIBERS.get(int(profile_id), ()))
    for q in targets:
        try:
            q.put_nowait(True)
        except Exception:
            pass


def changed_packets(profile_id: int, now: int | None = None) -> list[tuple[int, bytes]]:
    now_ts = int(time.time()) if now is None else int(now)
    payload = _json({
        'v': VERSION,
        'ok': True,
        'action': 'changed',
        'request_id': '',
        'server_time': now_ts,
        'day_key': quest_templates.today_key(now_ts),
    })
    return [(REPLY, struct.pack('<H', len(payload.encode('utf-8'))) + payload.encode('utf-8'))]


def _reply_packet(payload_dict: dict) -> tuple[int, bytes]:
    raw = _json(payload_dict).encode('utf-8')
    if len(raw) > MAX_REPLY_BYTES:
        raise QuestError('reply_too_large', 'Dữ liệu nhiệm vụ vượt giới hạn truyền tải.')
    return REPLY, struct.pack('<H', len(raw)) + raw


def _get_counter(db, profile_id: int, key: str, default: int = 0) -> int:
    row = db.execute(
        'SELECT value FROM quest_account_counters_v1 WHERE profile_id=? AND counter_key=?',
        (profile_id, key),
    ).fetchone()
    return int(row[0]) if row else default


def _set_counter_max(db, profile_id: int, key: str, value: int, now_ts: int) -> None:
    db.execute(
        'INSERT INTO quest_account_counters_v1(profile_id, counter_key, value, updated_at) '
        'VALUES(?,?,?,?) ON CONFLICT(profile_id, counter_key) DO UPDATE SET '
        'value=CASE WHEN quest_account_counters_v1.value > excluded.value '
        'THEN quest_account_counters_v1.value ELSE excluded.value END, updated_at=excluded.updated_at',
        (profile_id, key, int(value), now_ts),
    )


def _inc_counter(db, profile_id: int, key: str, delta: int, now_ts: int) -> None:
    if delta <= 0:
        return
    db.execute(
        'INSERT INTO quest_account_counters_v1(profile_id, counter_key, value, updated_at) '
        'VALUES(?,?,?,?) ON CONFLICT(profile_id, counter_key) DO UPDATE SET '
        'value=quest_account_counters_v1.value + excluded.value, updated_at=excluded.updated_at',
        (profile_id, key, int(delta), now_ts),
    )


def _load_counters(db, profile_id: int) -> dict[str, int]:
    return {
        str(r[0]): int(r[1])
        for r in db.execute(
            'SELECT counter_key, value FROM quest_account_counters_v1 WHERE profile_id=?',
            (profile_id,),
        )
    }


def _load_daily_state(db, profile_id: int, day_key: str) -> dict:
    row = db.execute(
        'SELECT fizz, online_seconds, last_heartbeat_at FROM quest_daily_state_v1 '
        'WHERE profile_id=? AND day_key=?',
        (profile_id, day_key),
    ).fetchone()
    if row is None:
        return {'fizz': 0, 'online_seconds': 0, 'last_heartbeat_at': None}
    return {'fizz': int(row[0]), 'online_seconds': int(row[1]), 'last_heartbeat_at': row[2]}


def _load_snapshot_context(db, profile_id: int, state: dict | None, now_ts: int) -> dict:
    day_key = quest_templates.today_key(now_ts)
    counters = _load_counters(db, profile_id)
    daily = _load_daily_state(db, profile_id, day_key)

    world_row = db.execute('SELECT state FROM worlds WHERE profile_id=?', (profile_id,)).fetchone()
    world_state = json.loads(world_row[0]) if world_row else {}
    level = int((state or {}).get('level') or world_state.get('level') or 1)
    exp = int((state or {}).get('exp') or world_state.get('exp') or 0)

    garage_rows = [
        json.loads(r[0])
        for r in db.execute('SELECT data, tank_id FROM garage WHERE profile_id=?', (profile_id,))
        if not is_retired_tank(int(r[1])) and not json.loads(r[0]).get('exist_time')  # not a tank on trial
    ]
    tank_levels = {int(t['tank_id']): int(t.get('level', 1)) for t in garage_rows}
    max_tank_level = max(tank_levels.values(), default=0)

    rank_row = db.execute(
        'SELECT MAX(rating) FROM rank_entries WHERE profile_id=? AND is_bot=0',
        (profile_id,),
    ).fetchone()
    elo = max(int((state or {}).get('elo') or 0), int(world_state.get('elo') or 0), int(rank_row[0] or 0))

    with storage.for_profile(profile_id):
        inv_row = db.execute('SELECT value FROM settings WHERE name=?', (storage.setting_key('inventory', profile_id),)).fetchone()
        inv = json.loads(inv_row[0]) if inv_row else {}
        helpers = inv.get('5') or []
        max_helper_level = max((int(h.get('level', 0)) for h in helpers), default=0)
        max_helper_star = max((int(h.get('rank', 0)) for h in helpers), default=0)

        cry_row = db.execute('SELECT value FROM settings WHERE name=?', (storage.setting_key('crystal_profile', profile_id),)).fetchone()
        cry = json.loads(cry_row[0]) if cry_row else {}
        equipped_crystals = sum(
            1
            for board in (cry.get('boards') or {}).values()
            for item_id in (board.get('items') or [])
            if int(item_id or 0) > 0
        )

    guild_joined = 0
    char_uuid = (state or {}).get('char_uuid') or world_state.get('char_uuid') or ''
    if char_uuid and storage.table_exists(db, 'guild_members'):
        columns = {row['name'] for row in db.execute('PRAGMA table_info(guild_members)')}
        if 'profile' in columns:
            g_row = db.execute('SELECT 1 FROM guild_members WHERE profile=?', (profile_id,)).fetchone()
        elif 'char_uuid' in columns:
            g_row = db.execute('SELECT 1 FROM guild_members WHERE char_uuid=?', (char_uuid,)).fetchone()
        else:
            g_row = None
        guild_joined = int(g_row is not None)

    # Check Asia/Ho_Chi_Minh login time windows (11:00..13:00 and 17:00..19:00) and latch for today.
    sec = quest_templates.seconds_since_midnight(now_ts)
    if 11 * 3600 <= sec < 13 * 3600:
        _set_counter_max(db, profile_id, f'daily:{day_key}:login_window:11', 1, now_ts)
        counters[f'daily:{day_key}:login_window:11'] = 1
    if 17 * 3600 <= sec < 19 * 3600:
        _set_counter_max(db, profile_id, f'daily:{day_key}:login_window:17', 1, now_ts)
        counters[f'daily:{day_key}:login_window:17'] = 1

    return {
        'profile_id': profile_id,
        'now': now_ts,
        'day_key': day_key,
        'level': level,
        'exp': exp,
        'elo': elo,
        'tank_count': len(tank_levels),
        'tank_levels': tank_levels,
        'max_tank_level': max_tank_level,
        'max_helper_level': max_helper_level,
        'max_helper_star': max_helper_star,
        'equipped_crystals': equipped_crystals,
        'guild_joined': guild_joined,
        'daily': daily,
        'counters': counters,
    }


def _counter(ctx: dict, key: str, daily: bool = False) -> int:
    if daily:
        return int(ctx['counters'].get(f"daily:{ctx['day_key']}:{key}", 0))
    return int(ctx['counters'].get(key, 0))


def _eval_quest_progress(qt: quest_templates.QuestTemplate, ctx: dict) -> int:
    ct = qt.check_type
    cid = qt.check_id
    is_daily = qt.reset_kind == 'daily'

    if qt.quest_id == 1016 and ct is None:
        return _counter(ctx, 'guild_donate', daily=True)
    if ct == 1:
        if cid == 9:
            return _counter(ctx, 'ranked_wins', daily=is_daily)
        return _counter(ctx, 'pvp_wins', daily=is_daily)
    if ct == 2:
        return 1 if _counter(ctx, 'best_match_multikill') >= qt.check_count else 0
    if ct == 3:
        return min(qt.check_count, _counter(ctx, 'best_match_kills'))
    if ct == 5:
        if qt.raw_type == 4:
            return ctx['level']
        if cid == 100:
            return _counter(ctx, 'ent_matches', daily=is_daily)
        if cid == 9:
            return _counter(ctx, 'ranked_matches', daily=is_daily)
        return _counter(ctx, 'pvp_matches', daily=is_daily)
    if ct == 7:
        return 1 if _counter(ctx, 'best_match_streak') >= qt.check_count else 0
    if ct == 10:
        return _counter(ctx, 'first_blood')
    if ct == 13:
        return _counter(ctx, 'ent_first_place', daily=is_daily)
    if ct == 15:
        return _counter(ctx, 'cc_count')
    if ct == 16:
        return _counter(ctx, 'revenge_count')
    if ct == 19:
        return ctx['tank_count']
    if ct == 24:
        return ctx['level']
    if ct == 27:
        action = quest_templates.SUPPORTED_UI_ACTIONS.get(cid or 0)
        if action == 'guild_join':
            return 1 if (ctx['guild_joined'] or _counter(ctx, 'ui:guild_join') > 0) else 0
        if action:
            return 1 if _counter(ctx, f'ui:{action}') > 0 else 0
        return 0
    if ct == 31:
        return _counter(ctx, 'pvp_kills', daily=is_daily)
    if ct == 33:
        return _counter(ctx, 'repair_box_kills' if cid == 6 else 'turret_kills')
    if ct == 36:
        return ctx['max_tank_level']
    if ct == 37:
        return 1 if (cid and cid in ctx['tank_levels']) else 0
    if ct == 44:
        if is_daily:
            return ctx['daily']['online_seconds'] // 60
        return _counter(ctx, 'total_online_minutes')
    if ct == 45:
        return _counter(ctx, 'base_wins')
    if ct in (46, 63):
        if not cid:
            return 0
        if cid in pve_catalog.HARD_TO_NORMAL:
            return _counter(ctx, f'pve_map:{cid}')
        hard_id = pve_catalog.NORMAL_TO_HARD.get(cid)
        return _counter(ctx, f'pve_map:{cid}') + (_counter(ctx, f'pve_map:{hard_id}') if hard_id else 0)
    if ct == 49:
        return _counter(ctx, 'shop_purchases', daily=is_daily)
    if ct == 52:
        return _counter(ctx, 'flag_captures')
    if ct == 62:
        return _counter(ctx, 'shop_cash_spent', daily=is_daily)
    if ct == 64:
        return ctx['max_helper_level']
    if ct == 66:
        return ctx['max_helper_star']
    if ct == 74:
        return _counter(ctx, 'pve_clears', daily=is_daily)
    if ct == 75:
        return _counter(ctx, 'stamina_buys', daily=is_daily)
    if ct == 83:
        return ctx['elo']
    if ct == 85:
        hard_maps = quest_templates.CHAPTER_HARD_MAPS.get(cid or 0, ())
        if not hard_maps:
            return 0
        return 1 if all(_counter(ctx, f'pve_map:{m}') > 0 for m in hard_maps) else 0
    if ct == 106:
        if qt.check_count == 39600:
            return _counter(ctx, 'login_window:11', daily=True)
        if qt.check_count == 61200:
            return _counter(ctx, 'login_window:17', daily=True)
        return 0
    if ct == 113:
        return 1 if (ctx['equipped_crystals'] > 0 or _counter(ctx, 'crystal_equip') > 0) else 0
    return 0


def _eval_achievement_progress(at: quest_templates.AchievementTemplate, ctx: dict) -> int:
    ct = at.check_type
    cid = at.check_id
    if ct == 1:
        return _counter(ctx, 'pvp_wins')
    if ct == 2:
        need = max(2, cid or at.check_count)
        return 1 if _counter(ctx, 'best_match_multikill') >= need else 0
    if ct == 3:
        return min(at.check_count, _counter(ctx, 'best_match_kills'))
    if ct == 5:
        return _counter(ctx, 'pvp_matches') + _counter(ctx, 'ent_matches')
    if ct == 6:
        return _counter(ctx, 'defeats')
    if ct == 7:
        return 1 if _counter(ctx, 'best_match_streak') >= at.check_count else 0
    if ct == 10:
        return _counter(ctx, 'first_blood')
    if ct == 11:
        return min(at.check_count, _counter(ctx, 'best_match_structures'))
    if ct == 14:
        return min(at.check_count, _counter(ctx, 'best_match_shields'))
    if ct == 15:
        return min(at.check_count, _counter(ctx, 'cc_count'))
    if ct == 16:
        return min(at.check_count, _counter(ctx, 'revenge_count'))
    if ct == 19:
        return ctx['tank_count']
    if ct == 36:
        return ctx['tank_levels'].get(cid or 0, 0)
    if ct == 72:
        return _counter(ctx, 'medals_earned')
    return 0


def _target_for_quest(qt: quest_templates.QuestTemplate) -> int:
    if qt.check_type in (2, 7, 27, 37, 85, 106, 113):
        return 1
    if qt.quest_id == 1016:
        return 10
    return max(1, qt.check_count)


def _target_for_achievement(at: quest_templates.AchievementTemplate) -> int:
    if at.check_type in (2, 7):
        return 1
    return max(1, at.check_count)


def _cycle_key(qt: quest_templates.QuestTemplate, day_key: str) -> str:
    return f'daily:{day_key}' if qt.reset_kind == 'daily' else 'lifetime'


def sync_account_snapshots(db, profile_id: int, state: dict | None = None, now: int | None = None) -> dict:
    """Recompute and persist progress for all active supported quests and achievements."""
    ensure_schema(db)
    now_ts = int(time.time()) if now is None else int(now)
    cat = quest_templates.load_catalog(db)
    ctx = _load_snapshot_context(db, profile_id, state, now_ts)
    day_key = ctx['day_key']

    existing_q = {
        (int(r['quest_id']), str(r['cycle_key'])): dict(r)
        for r in db.execute(
            'SELECT * FROM quest_progress_v1 WHERE profile_id=? AND (cycle_key=? OR cycle_key=?)',
            (profile_id, 'lifetime', f'daily:{day_key}'),
        )
    }

    # First evaluate claimed state so prerequisite resolution uses up-to-date claims.
    claimed_ids = {qid for (qid, _), r in existing_q.items() if r['state'] == 'claimed'}

    # Iterate active quests in deterministic ID order; multi-pass is unnecessary because
    # claiming (not auto-completion) unlocks dependents.
    for qid in sorted(cat.quests):
        qt = cat.quests[qid]
        if not qt.is_active_at(now_ts):
            continue
        ckey = _cycle_key(qt, day_key)
        prev = existing_q.get((qid, ckey))
        if prev and prev['state'] == 'claimed':
            continue
        prereq_ok = qt.pre_quest_id is None or qt.pre_quest_id in claimed_ids
        level_ok = ctx['level'] >= qt.start_level
        target = _target_for_quest(qt)
        if not prereq_ok or not level_ok:
            # Keep prerequisite-gated quests available/0 until unlocked; never claimable early.
            raw_prog = 0
        else:
            raw_prog = min(target, max(0, _eval_quest_progress(qt, ctx)))
        prev_prog = int(prev['progress']) if prev else 0
        prog = max(prev_prog, raw_prog) if (prev and prev['state'] == 'completed') else raw_prog
        if prog >= target:
            new_state = 'completed'
            comp_at = (prev['completed_at'] if prev and prev['completed_at'] is not None else now_ts)
        elif prog > 0:
            new_state = 'in_progress'
            comp_at = None
        else:
            new_state = 'available'
            comp_at = None
        if (prev is None or prev['state'] != new_state or int(prev['progress']) != prog
                or int(prev['target']) != target):
            db.execute(
                'INSERT INTO quest_progress_v1(profile_id, quest_id, cycle_key, state, progress, target, updated_at, completed_at) '
                'VALUES(?,?,?,?,?,?,?,?) '
                'ON CONFLICT(profile_id, quest_id, cycle_key) DO UPDATE SET '
                "state=CASE WHEN quest_progress_v1.state='claimed' THEN 'claimed' ELSE excluded.state END,"
                "progress=CASE WHEN quest_progress_v1.state='claimed' THEN quest_progress_v1.progress ELSE excluded.progress END,"
                'target=excluded.target, updated_at=excluded.updated_at,'
                'completed_at=COALESCE(quest_progress_v1.completed_at, excluded.completed_at)',
                (profile_id, qid, ckey, new_state, prog, target, now_ts, comp_at),
            )

    existing_a = {
        int(r['achievement_id']): dict(r)
        for r in db.execute('SELECT * FROM achievement_progress_v1 WHERE profile_id=?', (profile_id,))
    }
    for aid in sorted(cat.achievements):
        at = cat.achievements[aid]
        if not at.supported:
            continue
        prev = existing_a.get(aid)
        if prev and prev['claimed_at'] is not None:
            continue
        target = _target_for_achievement(at)
        raw_prog = min(target, max(0, _eval_achievement_progress(at, ctx)))
        prev_prog = int(prev['progress']) if prev else 0
        prog = max(prev_prog, raw_prog) if (prev and prev['completed_at'] is not None) else raw_prog
        comp_at = (prev['completed_at'] if prev and prev['completed_at'] is not None else (now_ts if prog >= target else None))
        if prev is None or int(prev['progress']) != prog or prev['completed_at'] != comp_at:
            db.execute(
                'INSERT INTO achievement_progress_v1(profile_id, achievement_id, progress, target, completed_at, honor_id) '
                'VALUES(?,?,?,?,?,?) '
                'ON CONFLICT(profile_id, achievement_id) DO UPDATE SET '
                'progress=CASE WHEN achievement_progress_v1.claimed_at IS NOT NULL THEN achievement_progress_v1.progress ELSE excluded.progress END,'
                'target=excluded.target,'
                'completed_at=COALESCE(achievement_progress_v1.completed_at, excluded.completed_at)',
                (profile_id, aid, prog, target, comp_at, at.honor_id),
            )
    return ctx


def ingest_match_settlement(db, event: MatchSettlementEvent | match_settlement_contract.MatchSettlementRecord) -> dict:
    """Idempotently process a MatchSettlementRecord/Event inside caller's write transaction or new one."""
    own_tx = not db.in_transaction
    if own_tx:
        db.execute('BEGIN IMMEDIATE')
    try:
        ensure_schema(db)
        completed_ms = int(getattr(event, 'completed_at_ms', 0) or 0)
        completed_sec = int(getattr(event, 'completed_at', 0) or (completed_ms // 1000 if completed_ms else 0) or time.time())
        now_ts = completed_sec
        mode_id = match_settlement_contract.normalize_mode_id(event.mode_id, map_id=int(event.map_id))
        cur = db.execute(
            'INSERT OR IGNORE INTO quest_match_receipts_v1(match_id, profile_id, mode_id, map_id, processed_at) '
            'VALUES(?,?,?,?,?)',
            (str(event.match_id), int(event.profile_id), mode_id, int(event.map_id), now_ts),
        )
        if cur.rowcount == 0:
            if own_tx:
                db.commit()
            return {'applied': False, 'duplicate': True}

        pid = int(event.profile_id)
        day_key = quest_templates.today_key(now_ts)
        stats = event.stats or {}

        if mode_id == 'pve':
            if event.result == 'win':
                _inc_counter(db, pid, 'pve_clears', 1, now_ts)
                _inc_counter(db, pid, f'daily:{day_key}:pve_clears', 1, now_ts)
                _inc_counter(db, pid, f'pve_map:{int(event.map_id)}', 1, now_ts)
        elif match_settlement_contract.is_entertainment_mode(mode_id):
            _inc_counter(db, pid, 'ent_matches', 1, now_ts)
            _inc_counter(db, pid, f'daily:{day_key}:ent_matches', 1, now_ts)
            if int(getattr(event, 'placement', 0) or 0) == 1 or (mode_id != 'happy' and event.result == 'win'):
                _inc_counter(db, pid, 'ent_first_place', 1, now_ts)
                _inc_counter(db, pid, f'daily:{day_key}:ent_first_place', 1, now_ts)
        elif mode_id in ('pvp', 'ranked', 'base', 'occupy'):
            _inc_counter(db, pid, 'pvp_matches', 1, now_ts)
            _inc_counter(db, pid, f'daily:{day_key}:pvp_matches', 1, now_ts)
            if mode_id == 'ranked':
                _inc_counter(db, pid, 'ranked_matches', 1, now_ts)
            if event.result == 'win':
                _inc_counter(db, pid, 'pvp_wins', 1, now_ts)
                _inc_counter(db, pid, f'daily:{day_key}:pvp_wins', 1, now_ts)
                if mode_id == 'ranked':
                    _inc_counter(db, pid, 'ranked_wins', 1, now_ts)
                if mode_id == 'base' or int(event.map_id) in (12, 14, 50, 169, 174):
                    _inc_counter(db, pid, 'base_wins', 1, now_ts)
            elif event.result == 'loss':
                _inc_counter(db, pid, 'defeats', 1, now_ts)

        kills = max(0, int(stats.get('kills', 0)))
        if kills > 0:
            _inc_counter(db, pid, 'pvp_kills', kills, now_ts)
            _inc_counter(db, pid, f'daily:{day_key}:pvp_kills', kills, now_ts)
            _set_counter_max(db, pid, 'best_match_kills', kills, now_ts)

        for stat_key, counter_key, is_max in (
            ('max_multikill', 'best_match_multikill', True),
            ('max_streak', 'best_match_streak', True),
            ('shield_gains', 'best_match_shields', True),
            ('first_blood', 'first_blood', False),
            ('cc_count', 'cc_count', False),
            ('revenge_count', 'revenge_count', False),
            ('turret_kills', 'turret_kills', False),
            ('repair_box_kills', 'repair_box_kills', False),
            ('flag_captures', 'flag_captures', False),
            ('medals_count', 'medals_earned', False),
        ):
            val = max(0, int(stats.get(stat_key, 0)))
            if val > 0:
                if is_max:
                    _set_counter_max(db, pid, counter_key, val, now_ts)
                else:
                    _inc_counter(db, pid, counter_key, val, now_ts)

        structures = max(0, int(stats.get('turret_kills', 0))) + max(0, int(stats.get('repair_box_kills', 0)))
        if structures > 0:
            _set_counter_max(db, pid, 'best_match_structures', structures, now_ts)

        sync_account_snapshots(db, pid, now=now_ts)
        if own_tx:
            db.commit()
        return {'applied': True, 'duplicate': False}
    except BaseException:
        if own_tx:
            db.rollback()
        raise


def ingest_account_action(
    db,
    profile_id: int,
    action: str,
    *,
    amount: int = 1,
    target_id: int = 0,
    meta: dict | None = None,
    now: int | None = None,
) -> dict:
    own_tx = not db.in_transaction
    if own_tx:
        db.execute('BEGIN IMMEDIATE')
    try:
        ensure_schema(db)
        now_ts = int(time.time()) if now is None else int(now)
        day_key = quest_templates.today_key(now_ts)
        amt = max(1, int(amount))

        if action == 'shop_purchase':
            _inc_counter(db, profile_id, 'shop_purchases', 1, now_ts)
            _inc_counter(db, profile_id, f'daily:{day_key}:shop_purchases', 1, now_ts)
            cash_spent = max(0, int((meta or {}).get('cash_spent', 0)))
            if cash_spent > 0:
                _inc_counter(db, profile_id, 'shop_cash_spent', cash_spent, now_ts)
                _inc_counter(db, profile_id, f'daily:{day_key}:shop_cash_spent', cash_spent, now_ts)
        elif action == 'stamina_buy':
            _inc_counter(db, profile_id, 'stamina_buys', amt, now_ts)
            _inc_counter(db, profile_id, f'daily:{day_key}:stamina_buys', amt, now_ts)
        elif action == 'guild_donate':
            _inc_counter(db, profile_id, 'guild_donate', amt, now_ts)
            _inc_counter(db, profile_id, f'daily:{day_key}:guild_donate', amt, now_ts)
        elif action == 'guild_join':
            _set_counter_max(db, profile_id, 'ui:guild_join', 1, now_ts)
        elif action == 'crystal_equip':
            _set_counter_max(db, profile_id, 'crystal_equip', 1, now_ts)
        elif action in ('leaderboard_view',):
            _set_counter_max(db, profile_id, f'ui:{action}', 1, now_ts)
        elif action == 'online_heartbeat':
            row = db.execute(
                'SELECT fizz, online_seconds, last_heartbeat_at FROM quest_daily_state_v1 '
                'WHERE profile_id=? AND day_key=?',
                (profile_id, day_key),
            ).fetchone()
            last_hb = int(row[2]) if row and row[2] is not None else None
            delta = min(300, max(0, now_ts - last_hb)) if last_hb is not None else min(300, amt)
            if row is None:
                db.execute(
                    'INSERT INTO quest_daily_state_v1(profile_id, day_key, fizz, online_seconds, last_heartbeat_at) '
                    'VALUES(?,?,?,?,?)',
                    (profile_id, day_key, 0, delta, now_ts),
                )
            else:
                db.execute(
                    'UPDATE quest_daily_state_v1 SET online_seconds=online_seconds+?, last_heartbeat_at=? '
                    'WHERE profile_id=? AND day_key=?',
                    (delta, now_ts, profile_id, day_key),
                )
            if delta >= 60:
                _inc_counter(db, profile_id, 'total_online_minutes', delta // 60, now_ts)
        elif action in ('tank_upgrade', 'helper_upgrade', 'helper_star'):
            pass  # Evaluated directly from authoritative garage / inventory snapshots.

        sync_account_snapshots(db, profile_id, now=now_ts)
        if own_tx:
            db.commit()
        return {'ok': True}
    except BaseException:
        if own_tx:
            db.rollback()
        raise


def _grant_exp(db, profile_id: int, state: dict | None, amount: int, cat: quest_templates.QuestCatalog) -> None:
    if amount <= 0:
        return
    row = db.execute('SELECT state FROM worlds WHERE profile_id=?', (profile_id,)).fetchone()
    if row is None:
        return
    world = json.loads(row[0])
    level = int(world.get('level') or 1)
    exp = int(world.get('exp') or 0) + int(amount)
    while level < 99:
        need = cat.char_level_exp.get(level, 0)
        if need <= 0 or exp < need:
            break
        exp -= need
        level += 1
    world['level'] = level
    world['exp'] = exp
    db.execute('UPDATE worlds SET state=? WHERE profile_id=?', (_json(world), profile_id))
    if isinstance(state, dict):
        state['level'] = level
        state['exp'] = exp


def _grant_stamina(db, profile_id: int, amount: int) -> list[tuple[int, bytes]]:
    if amount <= 0:
        return []
    with storage.for_profile(profile_id):
        try:
            st = pve_stamina._load(db)
        except ValueError:
            st = {'version': 1, 'thew': 0, 'thew_buy': 0, 'thew_vip': 0}
        new_thew = min(pve_stamina.MAX_THEW, int(st['thew']) + int(amount))
        st = {**st, 'thew': new_thew}
        pve_stamina._save(db, st)
        return [pve_stamina.notify(st)]


def _grant_fizz(db, profile_id: int, day_key: str, amount: int) -> None:
    if amount <= 0:
        return
    db.execute(
        'INSERT INTO quest_daily_state_v1(profile_id, day_key, fizz, online_seconds) VALUES(?,?,?,0) '
        'ON CONFLICT(profile_id, day_key) DO UPDATE SET fizz=quest_daily_state_v1.fizz + excluded.fizz',
        (profile_id, day_key, int(amount)),
    )


DAILY_QUEST_XU_KHOA = 50
ACHIEVEMENT_XU_KHOA_PER_SCORE = 10
# mail_rewards words its errors for a letter; the mission list needs its own.
CLAIM_ERRORS = {'bag_full': 'Túi không đủ chỗ. Dọn túi rồi nhận lại.', 'wallet_overflow': 'Ví đã đầy nên chưa nhận được.'}


def _wallet_gift_headroom(db, profile_id: int) -> int | None:
    """Return remaining capacity in currency[2] (Xu khóa), or None if no wallet row exists."""
    with storage.for_profile(int(profile_id)):
        raw = cosmetic_shop._get(db, cosmetic_shop.PROFILE)
    if not isinstance(raw, dict):
        return None
    currencies = raw.get('currency')
    if not isinstance(currencies, list) or len(currencies) != 6:
        return None
    return max(0, mail_rewards.MAX_INT - max(0, int(currencies[2])))


def claim_quest(
    db,
    state: dict | None,
    quest_id: int,
    *,
    profile_id: int | None = None,
    choice_index: int = 0,
    now: int | None = None,
    sync: bool = True,
) -> dict:
    """Atomically claim a completed quest reward. Idempotent and race-safe."""
    pid = int(profile_id if profile_id is not None else (state or {}).get('char_id') or storage.profile_id())
    now_ts = int(time.time()) if now is None else int(now)
    day_key = quest_templates.today_key(now_ts)
    own_tx = not db.in_transaction
    if own_tx:
        db.execute('BEGIN IMMEDIATE')
    try:
        ensure_schema(db)
        cat = quest_templates.load_catalog(db)
        qt = cat.quests.get(int(quest_id))
        if qt is None or not qt.supported:
            raise QuestError('quest_unsupported', 'Nhiệm vụ này không được hỗ trợ.')
        if qt.is_expired_at(now_ts):
            raise QuestError('quest_expired', 'Nhiệm vụ đã hết hạn.')

        if sync:
            sync_account_snapshots(db, pid, state=state, now=now_ts)
        ckey = _cycle_key(qt, day_key)
        row = db.execute(
            'SELECT state, progress, target, claimed_at FROM quest_progress_v1 '
            'WHERE profile_id=? AND quest_id=? AND cycle_key=?',
            (pid, int(quest_id), ckey),
        ).fetchone()
        if row is not None and row['state'] == 'claimed':
            if own_tx:
                db.commit()
            return {'already_claimed': True, 'quest_id': int(quest_id), 'packets': []}
        if row is None or row['state'] != 'completed':
            raise QuestError('quest_incomplete', 'Nhiệm vụ chưa hoàn thành hoặc chưa mở khóa.')

        if qt.pre_quest_id is not None:
            pre_qt = cat.quests.get(qt.pre_quest_id)
            pre_ckey = _cycle_key(pre_qt, day_key) if pre_qt else 'lifetime'
            pre_row = db.execute(
                'SELECT state FROM quest_progress_v1 WHERE profile_id=? AND quest_id=? AND cycle_key=?',
                (pid, qt.pre_quest_id, pre_ckey),
            ).fetchone()
            if pre_row is None or pre_row['state'] != 'claimed':
                raise QuestError('prereq_unclaimed', 'Cần nhận thưởng nhiệm vụ tiên quyết trước.')

        receipt = 'qclaim-' + uuid.uuid4().hex
        cur = db.execute(
            "UPDATE quest_progress_v1 SET state='claimed', claimed_at=?, updated_at=?, claim_receipt=? "
            "WHERE profile_id=? AND quest_id=? AND cycle_key=? AND state='completed' AND claimed_at IS NULL",
            (now_ts, now_ts, receipt, pid, int(quest_id), ckey),
        )
        if cur.rowcount == 0:
            if own_tx:
                db.commit()
            return {'already_claimed': True, 'quest_id': int(quest_id), 'packets': []}

        reward_items: list[dict] = []
        exp_gain = 0
        stamina_gain = 0
        fizz_gain = 0
        for r in qt.rewards:
            if r.kind in ('currency', 'item'):
                reward_items.append({'kind': r.kind, 'id': r.id, 'quantity': r.quantity})
            elif r.kind == 'exp':
                exp_gain += r.quantity
            elif r.kind == 'stamina':
                stamina_gain += r.quantity
            elif r.kind == 'fizz':
                fizz_gain += r.quantity
        if qt.choice_rewards:
            chosen = qt.choice_rewards[min(max(0, int(choice_index)), len(qt.choice_rewards) - 1)]
            reward_items.append({'kind': chosen.kind, 'id': chosen.id, 'quantity': chosen.quantity})

        # Bonus Xu khóa for daily quests (nType==1); existing nRewardGolden Bạc stays untouched.
        if qt.raw_type == 1 and DAILY_QUEST_XU_KHOA > 0:
            headroom = _wallet_gift_headroom(db, pid)
            if headroom is not None:
                existing_gift = sum(
                    item['quantity']
                    for item in reward_items
                    if item['kind'] == 'currency' and item['id'] == 'gift'
                )
                bonus_gift = min(DAILY_QUEST_XU_KHOA, max(0, headroom - existing_gift))
                if bonus_gift > 0:
                    reward_items.append({'kind': 'currency', 'id': 'gift', 'quantity': bonus_gift})

        # Merge duplicate currency/item IDs before passing to mail_rewards.plan.
        merged: dict[tuple[str, str], dict] = {}
        for item in reward_items:
            mkey = (item['kind'], str(item['id']))
            if mkey in merged:
                merged[mkey]['quantity'] += item['quantity']
            else:
                merged[mkey] = dict(item)

        packets: list[tuple[int, bytes]] = []
        if merged:
            with storage.for_profile(pid):
                plan_val = mail_rewards.plan(db, pid, list(merged.values()), available=cat.item_catalog)
                packets.extend(mail_rewards.commit_plan(db, state or {}, plan_val))

        _grant_exp(db, pid, state, exp_gain, cat)
        packets.extend(_grant_stamina(db, pid, stamina_gain))
        _grant_fizz(db, pid, day_key, fizz_gain)
        if sync:
            sync_account_snapshots(db, pid, state=state, now=now_ts)
        if own_tx:
            db.commit()
        rewards = [{'kind': i['kind'], 'id': i['id'], 'qty': i['quantity'],
                    'name': cat.item_catalog[f"{i['kind']}:{i['id']}"]['name']} for i in merged.values()]
        rewards += [_serialize_reward(r) for r in qt.rewards if r.kind not in ('currency', 'item')]
        return {'already_claimed': False, 'quest_id': int(quest_id), 'packets': packets, 'rewards': rewards}
    except BaseException:
        if own_tx:
            db.rollback()
        raise


def claim_achievement(
    db,
    state: dict | None,
    achievement_id: int,
    *,
    profile_id: int | None = None,
    now: int | None = None,
    sync: bool = True,
    pay: bool = True,
) -> dict:
    """Atomically claim one-time achievement score and honor title.

    ``pay=False``: the caller pays ``xu_khoa_granted`` itself (claim_all adds them up first).
    """
    pid = int(profile_id if profile_id is not None else (state or {}).get('char_id') or storage.profile_id())
    now_ts = int(time.time()) if now is None else int(now)
    own_tx = not db.in_transaction
    if own_tx:
        db.execute('BEGIN IMMEDIATE')
    try:
        ensure_schema(db)
        cat = quest_templates.load_catalog(db)
        at = cat.achievements.get(int(achievement_id))
        if at is None or not at.supported:
            raise QuestError('achievement_unsupported', 'Thành tựu này không được hỗ trợ.')

        if sync:
            sync_account_snapshots(db, pid, state=state, now=now_ts)
        row = db.execute(
            'SELECT progress, target, completed_at, claimed_at FROM achievement_progress_v1 '
            'WHERE profile_id=? AND achievement_id=?',
            (pid, int(achievement_id)),
        ).fetchone()
        if row is not None and row['claimed_at'] is not None:
            if own_tx:
                db.commit()
            return {'already_claimed': True, 'achievement_id': int(achievement_id), 'packets': []}
        if row is None or row['completed_at'] is None:
            raise QuestError('achievement_incomplete', 'Thành tựu chưa hoàn thành.')

        cur = db.execute(
            'UPDATE achievement_progress_v1 SET claimed_at=?, score_granted=? '
            'WHERE profile_id=? AND achievement_id=? AND completed_at IS NOT NULL AND claimed_at IS NULL',
            (now_ts, at.score, pid, int(achievement_id)),
        )
        if cur.rowcount == 0:
            if own_tx:
                db.commit()
            return {'already_claimed': True, 'achievement_id': int(achievement_id), 'packets': []}

        if at.honor_id:
            db.execute(
                'INSERT OR IGNORE INTO quest_honors_v1(profile_id, honor_id, unlocked_at) VALUES(?,?,?)',
                (pid, int(at.honor_id), now_ts),
            )
        packets: list[tuple[int, bytes]] = []
        xu_khoa_granted = 0
        if at.score > 0 and ACHIEVEMENT_XU_KHOA_PER_SCORE > 0:
            headroom = _wallet_gift_headroom(db, pid)
            if headroom is not None:
                xu_khoa_granted = min(int(at.score) * ACHIEVEMENT_XU_KHOA_PER_SCORE, headroom)
                if xu_khoa_granted > 0 and pay:
                    with storage.for_profile(pid):
                        plan_val = mail_rewards.plan(
                            db,
                            pid,
                            [{'kind': 'currency', 'id': 'gift', 'quantity': xu_khoa_granted}],
                            available=cat.item_catalog,
                        )
                        packets.extend(mail_rewards.commit_plan(db, state or {}, plan_val))
        if own_tx:
            db.commit()
        return {
            'already_claimed': False,
            'achievement_id': int(achievement_id),
            'score_granted': at.score,
            'xu_khoa_granted': xu_khoa_granted,
            'honor_id': at.honor_id,
            'packets': packets,
        }
    except BaseException:
        if own_tx:
            db.rollback()
        raise


def _claimable(db, profile_id: int, scope: str, cat: quest_templates.QuestCatalog, now_ts: int) -> list[int]:
    """Finished and unclaimed entries of one screen, as the red dot counts them."""
    if scope == 'achievements':
        return [int(r[0]) for r in db.execute(
            'SELECT achievement_id FROM achievement_progress_v1 WHERE profile_id=? '
            'AND completed_at IS NOT NULL AND claimed_at IS NULL ORDER BY achievement_id', (profile_id,))
            if int(r[0]) in cat.achievements and cat.achievements[int(r[0])].supported]
    day_key = quest_templates.today_key(now_ts)
    return [int(r[0]) for r in db.execute(
        "SELECT quest_id, cycle_key FROM quest_progress_v1 WHERE profile_id=? AND state='completed' ORDER BY quest_id",
        (profile_id,))
        if int(r[0]) in cat.quests and cat.quests[int(r[0])].is_active_at(now_ts)
        and r[1] == _cycle_key(cat.quests[int(r[0])], day_key)]


def claim_all(db, state: dict, scope: str, *, profile_id: int | None = None, now: int | None = None) -> dict:
    """Claim every finished reward of one screen in one transaction.

    An entry that cannot be paid (full bag, full wallet) is undone alone and listed in ``failed``.
    Claiming can unlock and finish the next quest, so passes repeat until nothing new is left.
    """
    pid = int(profile_id if profile_id is not None else state.get('char_id') or storage.profile_id())
    now_ts = int(time.time()) if now is None else int(now)
    held = {key: state[key] for key in ('level', 'exp') if key in state}
    db.execute('BEGIN IMMEDIATE')
    try:
        ensure_schema(db)
        cat = quest_templates.load_catalog(db)
        table = cat.achievements if scope == 'achievements' else cat.quests
        sync_account_snapshots(db, pid, state=state, now=now_ts)
        with storage.for_profile(pid):
            before = inventory_service.load(db)
        claimed, failed, totals, last, score, honors = [], {}, {}, {}, 0, []
        while True:
            todo = [ident for ident in _claimable(db, pid, scope, cat, now_ts) if ident not in failed]
            if not todo:
                break
            for ident in todo:
                db.execute('SAVEPOINT claim_one')
                try:
                    if scope == 'achievements':
                        result = claim_achievement(db, state, ident, profile_id=pid, now=now_ts, sync=False, pay=False)
                    elif table[ident].choice_rewards:
                        raise QuestError('choice_needed', 'Nhiệm vụ này cần tự chọn quà.')
                    else:
                        result = claim_quest(db, state, ident, profile_id=pid, now=now_ts, sync=False)
                except (QuestError, RewardError) as exc:
                    db.execute('ROLLBACK TO SAVEPOINT claim_one')
                    failed[ident] = {'id': ident, 'name': table[ident].name, 'message': CLAIM_ERRORS.get(exc.code, str(exc))}
                else:
                    claimed.append(ident)
                    last.update((packet[0], packet) for packet in result['packets'])
                    rewards = result.get('rewards', [])
                    if scope == 'achievements':
                        score += int(result['score_granted'])
                        if result['honor_id']:
                            honors.append(table[ident].honor_name or f"Danh hiệu {result['honor_id']}")
                        if result['xu_khoa_granted']:
                            rewards = [{'kind': 'currency', 'id': 'gift', 'qty': result['xu_khoa_granted'],
                                        'name': 'Xu khóa'}]
                    for reward in rewards:
                        total = totals.setdefault((reward['kind'], str(reward['id'])), dict(reward, qty=0))
                        total['qty'] += reward['qty']
                db.execute('RELEASE SAVEPOINT claim_one')
            sync_account_snapshots(db, pid, state=state, now=now_ts)
        gift = totals.get(('currency', 'gift')) if scope == 'achievements' else None
        if gift:
            gift['qty'] = min(gift['qty'], _wallet_gift_headroom(db, pid) or 0)
            if gift['qty']:
                with storage.for_profile(pid):
                    value = mail_rewards.plan(db, pid, [{'kind': 'currency', 'id': 'gift', 'quantity': gift['qty']}],
                                              available=cat.item_catalog)
                    last.update((packet[0], packet) for packet in mail_rewards.commit_plan(db, state, value))
            else:
                totals.clear()
        # One wallet, stamina and garage packet (each holds the final values) and one bag change.
        with storage.for_profile(pid):
            after = inventory_service.load(db)
        packets = [packet for mid, packet in last.items() if mid not in (1100, 1103)]
        packets += crystal_service.bag_updates(before, after, {int(c) for c in set(before) | set(after)})
        db.commit()
    except BaseException:
        db.rollback()
        state.update(held)
        raise
    return {'claimed_count': len(claimed), 'rewards': list(totals.values()), 'score_granted': score,
            'honors': honors, 'failed': list(failed.values()), 'packets': packets}


def _serialize_reward(r: quest_templates.QuestReward) -> dict:
    return {'kind': r.kind, 'id': r.id, 'qty': r.quantity, 'name': r.name}


def _spent_key(profile_id: int) -> str:
    return f'ach_spent_v1:{profile_id}'


def spent_points(db, profile_id: int) -> int:
    row = db.execute('SELECT value FROM settings WHERE name=?', (_spent_key(profile_id),)).fetchone()
    return int(row[0]) if row else 0


def exchange_skin(db, state: dict, item_id: int, pid: int, now_ts: int) -> tuple[str, list]:
    """Pay a shop skin with achievement points. The score of the profile page stays; only the spent part grows."""
    from bangbang.services import normal_shop_service
    offer = next((o for o in normal_shop_service.catalog()['offers']
                  if o['itemId'] == item_id and o['grantKind'] == 'skin' and o.get('points')), None)
    if offer is None:
        raise QuestError('skin_unknown', 'Skin này chưa đổi được bằng điểm thành tựu.')
    if state.get('battle') or state.get('started_room') or state.get('tank_selection'):
        raise QuestError('exchange_phase', 'Về sảnh để đổi skin.')
    points = get_snapshot(db, pid, state=state, category='achievements', now=now_ts, sync=False)['summary']['ach_points']
    if points < offer['points']:
        raise QuestError('points_short', f"Cần {offer['points']} điểm thành tựu, bạn còn {points}.")
    value = mail_rewards.plan(db, pid, [dict(kind='item', id=item_id, quantity=1)])
    db.execute('INSERT INTO settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',
               (_spent_key(pid), str(spent_points(db, pid) + offer['points'])))
    return f"Đã đổi {offer['points']} điểm lấy skin {offer['name']}.", mail_rewards.commit_plan(db, state, value)


def get_snapshot(
    db,
    profile_id: int,
    *,
    state: dict | None = None,
    category: str = 'all',
    now: int | None = None,
    sync: bool = True,
) -> dict:
    now_ts = int(time.time()) if now is None else int(now)
    ensure_schema(db)
    if sync:
        if db.in_transaction:
            sync_account_snapshots(db, profile_id, state=state, now=now_ts)
        else:
            db.execute('BEGIN IMMEDIATE')
            try:
                sync_account_snapshots(db, profile_id, state=state, now=now_ts)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    cat = quest_templates.load_catalog(db)
    day_key = quest_templates.today_key(now_ts)
    daily = _load_daily_state(db, profile_id, day_key)

    q_rows = {
        (int(r['quest_id']), str(r['cycle_key'])): dict(r)
        for r in db.execute(
            'SELECT * FROM quest_progress_v1 WHERE profile_id=? AND (cycle_key=? OR cycle_key=?)',
            (profile_id, 'lifetime', f'daily:{day_key}'),
        )
    }
    claimed_ids = {qid for (qid, _), r in q_rows.items() if r['state'] == 'claimed'}

    counts = {'main_claimable': 0, 'daily_claimable': 0, 'event_claimable': 0, 'ach_claimable': 0}
    quests_out: list[dict] = []
    for qid in sorted(cat.quests):
        qt = cat.quests[qid]
        if not qt.is_active_at(now_ts):
            continue
        ckey = _cycle_key(qt, day_key)
        row = q_rows.get((qid, ckey))
        st = row['state'] if row else 'available'
        prog = int(row['progress']) if row else 0
        tgt = int(row['target']) if row else _target_for_quest(qt)
        prereq_met = qt.pre_quest_id is None or qt.pre_quest_id in claimed_ids
        if st == 'completed':
            counts[f'{qt.category}_claimable'] += 1
        if category in ('all', qt.category):
            entry = {
                'id': qid,
                'cat': qt.category,
                'name': qt.name,
                'desc': qt.check_desc or qt.desc,
                'state': st,
                'p': prog,
                't': tgt,
                'pre_ok': prereq_met,
                'rw': (
                    [_serialize_reward(r) for r in qt.rewards]
                    + ([{'kind': 'currency', 'id': 'gift', 'qty': DAILY_QUEST_XU_KHOA, 'name': 'Xu khóa'}]
                       if qt.raw_type == 1 and DAILY_QUEST_XU_KHOA > 0 else [])
                ),
            }
            if qt.pre_quest_id is not None:
                entry['pre'] = qt.pre_quest_id
            if qt.end_time is not None:
                entry['end'] = qt.end_time
            if qt.choice_rewards:
                entry['ch'] = [_serialize_reward(r) for r in qt.choice_rewards]
            quests_out.append(entry)

    a_rows = {
        int(r['achievement_id']): dict(r)
        for r in db.execute('SELECT * FROM achievement_progress_v1 WHERE profile_id=?', (profile_id,))
    }
    ach_score = 0
    achs_out: list[dict] = []
    for aid in sorted(cat.achievements):
        at = cat.achievements[aid]
        if not at.supported:
            continue
        row = a_rows.get(aid)
        prog = int(row['progress']) if row else 0
        tgt = int(row['target']) if row else _target_for_achievement(at)
        completed = bool(row and row['completed_at'] is not None)
        claimed = bool(row and row['claimed_at'] is not None)
        if claimed:
            ach_score += int(row['score_granted'] or at.score)
            st = 'claimed'
        elif completed:
            counts['ach_claimable'] += 1
            st = 'completed'
        elif prog > 0:
            st = 'in_progress'
        else:
            st = 'available'
        if category in ('all', 'achievements'):
            a_entry = {
                'id': aid,
                'cat': at.category,
                'name': at.name,
                'desc': at.desc,
                'state': st,
                'p': prog,
                't': tgt,
                'score': at.score,
                'core': at.is_core,
            }
            if at.honor_id is not None:
                a_entry['honor_id'] = at.honor_id
                a_entry['honor_name'] = at.honor_name
            achs_out.append(a_entry)

    honors = [
        {'id': int(r[0]), 'name': _honor_name(cat, int(r[0]))}
        for r in db.execute('SELECT honor_id FROM quest_honors_v1 WHERE profile_id=? ORDER BY unlocked_at, honor_id', (profile_id,))
    ]

    summary = {
        **counts,
        'total_claimable': sum(counts.values()),
        'fizz': daily['fizz'],
        'online_minutes': daily['online_seconds'] // 60,
        'achievement_score': ach_score,
        'ach_points': max(0, ach_score - spent_points(db, profile_id)),
        'honors': honors,
        'shown_honor': shown_honor(db, profile_id)[0],
    }
    return {
        'category': category,
        'day_key': day_key,
        'server_time': now_ts,
        'summary': summary,
        'quests': quests_out,
        'achievements': achs_out,
    }


def decode_request(body: bytes) -> dict:
    if len(body) < 2 or len(body) > MAX_REQUEST_BYTES:
        raise ValueError('Yêu cầu nhiệm vụ vượt kích thước cho phép.')
    size, = struct.unpack_from('<H', body, 0)
    if 2 + size != len(body):
        raise ValueError('Khung dữ liệu nhiệm vụ không khớp độ dài.')
    value = json.loads(body[2:].decode('utf-8'))
    if not isinstance(value, dict) or value.get('v') != VERSION:
        raise ValueError('Phiên bản giao thức nhiệm vụ không hợp lệ.')
    req_id = value.get('request_id')
    if not isinstance(req_id, str) or not _ID.match(req_id):
        raise ValueError('Mã yêu cầu nhiệm vụ không hợp lệ.')
    action = value.get('action')
    if action not in ('list', 'claim_quest', 'claim_achievement', 'claim_all', 'show_honor', 'ui_action', 'heartbeat',
                      'exchange_skin', 'tank_card'):
        raise ValueError('Thao tác nhiệm vụ không hợp lệ.')
    if action == 'list':
        cat = value.get('category', 'all')
        if cat not in ('all', 'main', 'daily', 'event', 'achievements'):
            raise ValueError('Danh mục nhiệm vụ không hợp lệ.')
    elif action == 'claim_quest':
        qid = value.get('quest_id')
        ch = value.get('choice_index', 0)
        if type(qid) is not int or qid <= 0 or type(ch) is not int or not 0 <= ch <= 2:
            raise ValueError('Mã nhiệm vụ hoặc quà chọn không hợp lệ.')
    elif action == 'claim_achievement':
        aid = value.get('achievement_id')
        if type(aid) is not int or aid <= 0:
            raise ValueError('Mã thành tựu không hợp lệ.')
    elif action == 'show_honor':
        hid = value.get('honor_id')
        if type(hid) is not int or not 0 <= hid <= 0xffffffff:
            raise ValueError('Mã danh hiệu không hợp lệ.')
    elif action in ('exchange_skin', 'tank_card'):
        if type(value.get('item_id')) is not int or value['item_id'] <= 0:
            raise ValueError('Mã vật phẩm không hợp lệ.')
        if action == 'tank_card' and value.get('op') not in ('tank', 'trial', 'sell'):
            raise ValueError('Cách dùng thẻ không hợp lệ.')
    elif action == 'claim_all':
        if value.get('scope') not in ('quests', 'achievements'):
            raise ValueError('Danh mục nhận tất cả không hợp lệ.')
    elif action == 'ui_action':
        act = value.get('ui_action')
        if act not in ('leaderboard_view',):
            raise ValueError('Thao tác giao diện nhiệm vụ không hợp lệ.')
    return value


def _compact_list_reply(req_id: str, snap: dict) -> tuple[int, bytes]:
    """Ensure list reply strictly fits inside MAX_REPLY_BYTES without silent truncation."""
    payload = {
        'v': VERSION,
        'ok': True,
        'action': 'list',
        'request_id': req_id,
        'truncated': False,
        **snap,
    }
    raw = _json(payload).encode('utf-8')
    if len(raw) <= MAX_REPLY_BYTES:
        return REPLY, struct.pack('<H', len(raw)) + raw
    # Long lists repeat the same few reward names: send each name once, the client puts them back.
    names = payload['names'] = {}
    for q in payload['quests']:
        for reward in (*q['rw'], *q.get('ch', ())):
            if names.setdefault(f"{reward['kind']}:{reward['id']}", reward['name']) == reward['name']:
                del reward['name']
    raw = _json(payload).encode('utf-8')
    if len(raw) <= MAX_REPLY_BYTES:
        return REPLY, struct.pack('<H', len(raw)) + raw
    # When 'all' exceeds 60KB, drop descriptions on non-claimable locked/claimed tail or keep priority rows.
    for q in payload['quests']:
        if len(q.get('desc', '')) > 64:
            q['desc'] = q['desc'][:64]
    raw = _json(payload).encode('utf-8')
    if len(raw) <= MAX_REPLY_BYTES:
        return REPLY, struct.pack('<H', len(raw)) + raw
    # Final fallback: keep active/claimable/in-progress rows first so response never fails size limit.
    payload['truncated'] = True
    def _prio(row):
        return {'completed': 0, 'in_progress': 1, 'available': 2, 'claimed': 3}.get(row['state'], 4)
    payload['quests'] = sorted(payload['quests'], key=lambda r: (_prio(r), r['id']))
    payload['achievements'] = sorted(payload['achievements'], key=lambda r: (_prio(r), r['id']))
    raw = _json(payload).encode('utf-8')
    if len(raw) <= MAX_REPLY_BYTES:
        return REPLY, struct.pack('<H', len(raw)) + raw
    payload['truncated'] = True
    while len(raw) > MAX_REPLY_BYTES and (payload['quests'] or payload['achievements']):
        if len(payload['quests']) >= len(payload['achievements']):
            payload['quests'].pop()
        else:
            payload['achievements'].pop()
        raw = _json(payload).encode('utf-8')
    return _reply_packet(payload)


def handle_request(db, state: dict, body: bytes, now: int | None = None) -> tuple[list[tuple[int, bytes]], list[tuple[int, bytes]]]:
    """Handle C60010 request. Returns (reply_packets, extra_native_packets)."""
    req_id = ''
    action = 'list'
    try:
        req = decode_request(body)
        req_id = req['request_id']
        action = req['action']
        pid = int(state.get('char_id') or storage.profile_id())
        now_ts = int(time.time()) if now is None else int(now)

        if action == 'list':
            snap = get_snapshot(db, pid, state=state, category=req.get('category', 'all'), now=now_ts, sync=True)
            return [_compact_list_reply(req_id, snap)], tank_cards.expire(db, state, now_ts)

        if action in ('exchange_skin', 'tank_card'):
            ensure_schema(db)
            db.execute('BEGIN IMMEDIATE')
            try:
                message, packets = (exchange_skin(db, state, req['item_id'], pid, now_ts) if action == 'exchange_skin'
                                    else tank_cards.use(db, state, req['op'], req['item_id'], now_ts))
                snap = get_snapshot(db, pid, state=state, category='achievements', now=now_ts, sync=False)
                reply = _reply_packet({'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id, 'message': message,
                                       'summary': snap['summary'], 'server_time': now_ts})
                db.commit()
            except BaseException:
                db.rollback()
                raise
            return [reply], packets

        if action == 'show_honor':
            ensure_schema(db)
            hid = req['honor_id']
            own_tx = not db.in_transaction
            if own_tx:
                db.execute('BEGIN IMMEDIATE')
            try:
                if hid and not db.execute(
                    'SELECT 1 FROM quest_honors_v1 WHERE profile_id=? AND honor_id=?', (pid, hid),
                ).fetchone():
                    raise QuestError('honor_locked', 'Bạn chưa mở khóa danh hiệu này.')
                db.execute(
                    'INSERT INTO quest_shown_honor_v1(profile_id, honor_id) VALUES(?,?) '
                    'ON CONFLICT(profile_id) DO UPDATE SET honor_id=excluded.honor_id', (pid, hid),
                )
                snap = get_snapshot(db, pid, state=state, category='achievements', now=now_ts, sync=False)
                reply = _reply_packet({'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id,
                                       'summary': snap['summary'], 'server_time': now_ts})
                if own_tx:
                    db.commit()
            except BaseException:
                if own_tx:
                    db.rollback()
                raise
            return [reply], []

        if action == 'ui_action':
            ingest_account_action(db, pid, req['ui_action'], now=now_ts)
            snap = get_snapshot(db, pid, state=state, category='all', now=now_ts, sync=False)
            return [_reply_packet({'v': VERSION, 'ok': True, 'action': 'ui_action', 'request_id': req_id, 'summary': snap['summary'], 'server_time': now_ts})], []

        if action == 'heartbeat':
            ingest_account_action(db, pid, 'online_heartbeat', amount=60, now=now_ts)
            snap = get_snapshot(db, pid, state=state, category='daily', now=now_ts, sync=False)
            return [_reply_packet({'v': VERSION, 'ok': True, 'action': 'heartbeat', 'request_id': req_id, 'summary': snap['summary'], 'server_time': now_ts})], []

        if action == 'claim_quest':
            res = claim_quest(db, state, req['quest_id'], profile_id=pid, choice_index=req.get('choice_index', 0), now=now_ts)
            snap = get_snapshot(db, pid, state=state, category='all', now=now_ts, sync=False)
            return [_reply_packet({
                'v': VERSION,
                'ok': True,
                'action': 'claim_quest',
                'request_id': req_id,
                'quest_id': res['quest_id'],
                'already_claimed': res['already_claimed'],
                'summary': snap['summary'],
                'server_time': now_ts,
            })], res['packets'] + progress_packets(state)

        if action == 'claim_achievement':
            res = claim_achievement(db, state, req['achievement_id'], profile_id=pid, now=now_ts)
            snap = get_snapshot(db, pid, state=state, category='achievements', now=now_ts, sync=False)
            return [_reply_packet({
                'v': VERSION,
                'ok': True,
                'action': 'claim_achievement',
                'request_id': req_id,
                'achievement_id': res['achievement_id'],
                'already_claimed': res['already_claimed'],
                'score_granted': res.get('score_granted', 0),
                'honor_id': res.get('honor_id'),
                'summary': snap['summary'],
                'server_time': now_ts,
            })], res['packets']

        if action == 'claim_all':
            res = claim_all(db, state, req['scope'], profile_id=pid, now=now_ts)
            packets = res.pop('packets')
            snap = get_snapshot(db, pid, state=state, category='achievements', now=now_ts, sync=False)
            return [_reply_packet({
                'v': VERSION,
                'ok': True,
                'action': 'claim_all',
                'request_id': req_id,
                'scope': req['scope'],
                **res,
                'failed': res['failed'][:20],
                'failed_count': len(res['failed']),
                'summary': snap['summary'],
                'server_time': now_ts,
            })], packets + progress_packets(state)

        raise QuestError('unsupported_action', 'Thao tác nhiệm vụ không hợp lệ.')
    except (QuestError, RewardError) as exc:
        return [_reply_packet({'v': VERSION, 'ok': False, 'action': action, 'request_id': req_id, 'error': exc.envelope()})], []
    except (ValueError, UnicodeError, json.JSONDecodeError, struct.error) as exc:
        err = {'code': 'invalid_request', 'message': str(exc)}
        return [_reply_packet({'v': VERSION, 'ok': False, 'action': action, 'request_id': req_id, 'error': err})], []
