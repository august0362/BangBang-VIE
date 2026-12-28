"""Authoritative, idempotent Xu khóa / Bạc / EXP rewards for matches & World Boss.

Currency slot mapping (S1016 / S1039 `<HH6i`, Eo = ["cash","golden","silver",...]):
  - index 0 (`cash`, coinType 1): Xu vàng
  - index 1 (`golden`, coinType 2): Bạc
  - index 2 (`silver` / `gift`, coinType 3): Xu khóa
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import json
import struct
import time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bangbang.persistence import storage
from bangbang.services import cosmetic_shop_service as cosmetic_shop

MAX_INT = 0x7fffffff
GOLDEN_INDEX = 1
XU_KHOA_INDEX = 2

# Normal PvP / Occupy / Base / Escort / Death
NORMAL_MATCH_REWARDS: dict[str, tuple[int, int, int]] = {
    'win': (150, 500, 100),   # (xu_khoa, golden/Bạc, exp)
    'draw': (100, 300, 60),
    'loss': (60, 200, 40),
}
# Ranked matches
RANKED_MATCH_REWARDS: dict[str, tuple[int, int, int]] = {
    'win': (250, 500, 100),
    'draw': (150, 300, 60),
    'loss': (100, 200, 40),
}
MVP_BONUS_XU_KHOA = 50
FIRST_WIN_BONUS_XU_KHOA = 300
PVE_CLEAR_XU_KHOA = 120
WORLD_BOSS_XU_KHOA = 200

try:
    VN_TZ = ZoneInfo('Asia/Ho_Chi_Minh')
except ZoneInfoNotFoundError:  # pragma: no cover - Windows fallback without tzdata
    VN_TZ = timezone(timedelta(hours=7))

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS match_currency_rewards_v1 (
        match_id TEXT NOT NULL,
        profile_id INTEGER NOT NULL,
        mode_id TEXT NOT NULL,
        day_key TEXT NOT NULL,
        result TEXT NOT NULL,
        xu_khoa INTEGER NOT NULL DEFAULT 0,
        golden INTEGER NOT NULL DEFAULT 0,
        exp INTEGER NOT NULL DEFAULT 0,
        first_win_bonus INTEGER NOT NULL DEFAULT 0,
        mvp_bonus INTEGER NOT NULL DEFAULT 0,
        payload_json TEXT NOT NULL,
        granted_ms INTEGER NOT NULL,
        PRIMARY KEY(match_id, profile_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS match_currency_rewards_first_win
    ON match_currency_rewards_v1(profile_id, day_key, first_win_bonus)
    """,
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def day_key_vn(now_sec: float | int | None = None) -> str:
    ts = float(time.time() if now_sec is None else now_sec)
    return datetime.fromtimestamp(ts, tz=VN_TZ).strftime('%Y-%m-%d')


def ensure_schema(db) -> None:
    for stmt in _SCHEMA:
        db.execute(stmt)


def wallet_packet(currencies: list[int]) -> tuple[int, bytes]:
    return (1039, struct.pack('<HH6i', 2, 0, *currencies))


def credit_wallet(
    db,
    profile_id: int,
    *,
    xu_khoa: int = 0,
    golden: int = 0,
) -> tuple[list[int] | None, list[tuple[int, bytes]]]:
    """Atomically credit raw wallet (capped at MAX_INT) inside caller's tx.

    Reads/writes the raw SQLite wallet without persisting admin_perks.fill_wallet,
    while emitting the display-masked balance in S1039 for admin sessions.
    """
    add_gift = max(0, int(xu_khoa))
    add_gold = max(0, int(golden))
    if add_gift == 0 and add_gold == 0:
        return None, []
    with storage.for_profile(int(profile_id)):
        raw = cosmetic_shop._get(db, cosmetic_shop.PROFILE)
        if not isinstance(raw, dict):
            return None, []
        currencies = raw.get('currency')
        if not isinstance(currencies, list) or len(currencies) != 6:
            return None, []
        updated = [max(0, min(MAX_INT, int(v))) for v in currencies]
        updated[GOLDEN_INDEX] = min(MAX_INT, updated[GOLDEN_INDEX] + add_gold)
        updated[XU_KHOA_INDEX] = min(MAX_INT, updated[XU_KHOA_INDEX] + add_gift)
        raw['currency'] = updated
        cosmetic_shop._set(db, cosmetic_shop.PROFILE, raw)
        from bangbang.services import admin_perks
        display = admin_perks.fill_wallet(db, deepcopy(raw))['currency']
        return list(updated), [wallet_packet(display)]


def _char_level_exp_table(db) -> dict[int, int]:
    """Read CharLevelTemplate_table.xml safely without failing minimal test DBs."""
    try:
        rec = db.execute(
            'SELECT sql_table FROM template_sources WHERE filename=?',
            ('CharLevelTemplate_table.xml',),
        ).fetchone()
        if rec is None:
            return {}
        table = storage.quote(rec[0])
        out: dict[int, int] = {}
        for idx, row in enumerate(db.execute(f'SELECT * FROM {table} ORDER BY _ordinal')):
            d = dict(row)
            lvl_raw = d.get('nLevel')
            need_raw = d.get('iNeedExp')
            lvl = int(float(lvl_raw)) if lvl_raw not in (None, '') else idx
            need = int(float(need_raw)) if need_raw not in (None, '') else 0
            if need > 0:
                out[lvl] = need
        return out
    except Exception:
        return {}


def grant_exp(db, profile_id: int, state: dict[str, Any] | None, amount: int) -> dict[str, int]:
    """Add character EXP and advance level inside caller's tx."""
    gain = max(0, int(amount))
    if gain <= 0:
        return {'exp': int((state or {}).get('exp') or 0), 'level': int((state or {}).get('level') or 1)}
    thresholds = _char_level_exp_table(db)
    base_level = int((state or {}).get('level') or 1)
    base_exp = int((state or {}).get('exp') or 0)
    if state is None:
        row = db.execute('SELECT state FROM worlds WHERE profile_id=?', (int(profile_id),)).fetchone()
        if row is not None:
            world = json.loads(row[0])
            base_level = int(world.get('level') or 1)
            base_exp = int(world.get('exp') or 0)
    level = base_level
    exp = min(MAX_INT, base_exp + gain)
    while level < 99:
        need = thresholds.get(level, 0)
        if need <= 0 or exp < need:
            break
        exp -= need
        level += 1
    if isinstance(state, dict):
        state['level'] = level
        state['exp'] = exp
    return {'exp': exp, 'level': level}


def compute_is_mvp(arena, actor, winner_camp: int) -> bool:
    """Exact same MVP rule as pk_rules.settlement."""
    if arena is None or actor is None or not winner_camp:
        return False
    pk = getattr(arena, 'pk', None) or {}
    all_stats = pk.get('stats') or {}
    if not all_stats:
        return False
    winners = [i for i in all_stats if i in arena.actors and arena.actors[i].camp == winner_camp]
    if not winners:
        return False
    mvp = max(
        winners,
        key=lambda i: (
            Fraction(all_stats[i][1] + all_stats[i][3], max(1, all_stats[i][0])),
            all_stats[i][6],
            -i,
        ),
    )
    return mvp == actor.id


def _has_first_win_today(db, profile_id: int, day_key: str) -> bool:
    row = db.execute(
        'SELECT 1 FROM match_currency_rewards_v1 '
        'WHERE profile_id=? AND day_key=? AND first_win_bonus>0 LIMIT 1',
        (int(profile_id), day_key),
    ).fetchone()
    return row is not None


def grant_match_reward(
    db,
    state: dict[str, Any],
    arena,
    summary: dict[str, Any],
    *,
    player=None,
    now_ms: int | None = None,
) -> tuple[dict[str, Any] | None, list[tuple[int, bytes]]]:
    """Idempotently grant Xu khóa / Bạc / EXP for PvP / Occupy / Base / Escort / Death / Ranked."""
    ensure_schema(db)
    room = state.get('room') or {}
    battle = state.get('battle') or {}
    if (
        getattr(arena, 'tank_test', False)
        or room.get('tank_test')
        or room.get('mode') == 'test_desert'
        or room.get('mode_key') == 'test_desert'
        or summary.get('forfeit')
        or battle.get('forfeit')
    ):
        return None, []
    match_id = str(summary.get('match_uuid') or battle.get('match_uuid') or '')
    profile_id = int(state.get('char_id') or 0)
    if not match_id or not profile_id:
        return None, []

    existing = db.execute(
        'SELECT payload_json FROM match_currency_rewards_v1 WHERE match_id=? AND profile_id=?',
        (match_id, profile_id),
    ).fetchone()
    if existing is not None:
        return json.loads(existing[0]), []

    ranked = bool(summary.get('ranked'))
    outcome = str(summary.get('outcome') or 'draw').strip().lower()
    if outcome not in ('win', 'draw', 'loss'):
        outcome = 'draw'

    table = RANKED_MATCH_REWARDS if ranked else NORMAL_MATCH_REWARDS
    base_xu, golden, exp = table[outcome]
    pk = getattr(arena, 'pk', None) or {}
    actor = player or getattr(arena, 'player', None)
    winner_camp = int(summary.get('winner_camp') or pk.get('winner') or 0)
    is_mvp = (outcome == 'win') and compute_is_mvp(arena, actor, winner_camp)
    mvp_bonus = MVP_BONUS_XU_KHOA if is_mvp else 0

    granted_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    day_key = day_key_vn(granted_ms / 1000.0)
    first_win_bonus = (
        FIRST_WIN_BONUS_XU_KHOA
        if outcome == 'win' and not _has_first_win_today(db, profile_id, day_key)
        else 0
    )
    total_xu = base_xu + mvp_bonus + first_win_bonus

    mode_id = 'ranked' if ranked else 'pvp'
    if not ranked:
        from bangbang.services import match_settlement_contract as _msc
        room = state.get('room') or {}
        mode_id = _msc.normalize_mode_id(
            room.get('mode_key'),
            map_id=int(summary.get('map_id') or getattr(getattr(arena, 'geometry', None), 'id', 0) or 0),
            ranked=False,
        )

    reward = {
        'mode_id': mode_id,
        'result': outcome,
        'day_key': day_key,
        'base_xu_khoa': base_xu,
        'mvp_bonus': mvp_bonus,
        'first_win_bonus': first_win_bonus,
        'xu_khoa': total_xu,
        'golden': golden,
        'exp': exp,
        'is_mvp': is_mvp,
        'is_first_win': first_win_bonus > 0,
    }
    db.execute(
        'INSERT INTO match_currency_rewards_v1('
        'match_id,profile_id,mode_id,day_key,result,xu_khoa,golden,exp,'
        'first_win_bonus,mvp_bonus,payload_json,granted_ms'
        ') VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
        (
            match_id,
            profile_id,
            mode_id,
            day_key,
            outcome,
            total_xu,
            golden,
            exp,
            first_win_bonus,
            mvp_bonus,
            _json(reward),
            granted_ms,
        ),
    )
    _, packets = credit_wallet(db, profile_id, xu_khoa=total_xu, golden=golden)
    grant_exp(db, profile_id, state, exp)
    return reward, packets


def grant_pve_reward(
    db,
    profile_id: int,
    run_id: str,
    *,
    now_ms: int | None = None,
) -> tuple[dict[str, Any] | None, list[tuple[int, bytes]]]:
    """Idempotently grant Xu khóa for a solo PvE stage clear."""
    ensure_schema(db)
    pid = int(profile_id)
    match_id = f'pve:{run_id}'
    existing = db.execute(
        'SELECT payload_json FROM match_currency_rewards_v1 WHERE match_id=? AND profile_id=?',
        (match_id, pid),
    ).fetchone()
    if existing is not None:
        return json.loads(existing[0]), []

    granted_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    day_key = day_key_vn(granted_ms / 1000.0)
    reward = {
        'mode_id': 'pve',
        'result': 'win',
        'day_key': day_key,
        'xu_khoa': PVE_CLEAR_XU_KHOA,
        'golden': 0,
        'exp': 0,
        'first_win_bonus': 0,
        'mvp_bonus': 0,
    }
    db.execute(
        'INSERT INTO match_currency_rewards_v1('
        'match_id,profile_id,mode_id,day_key,result,xu_khoa,golden,exp,'
        'first_win_bonus,mvp_bonus,payload_json,granted_ms'
        ') VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
        (
            match_id,
            pid,
            'pve',
            day_key,
            'win',
            PVE_CLEAR_XU_KHOA,
            0,
            0,
            0,
            0,
            _json(reward),
            granted_ms,
        ),
    )
    _, packets = credit_wallet(db, pid, xu_khoa=PVE_CLEAR_XU_KHOA)
    return reward, packets


def grant_world_boss_reward(
    db,
    profile_id: int,
    round_id: int,
    *,
    now_ms: int | None = None,
) -> tuple[dict[str, Any] | None, list[tuple[int, bytes]]]:
    """Idempotently grant Xu khóa for participating in a closed World Boss round."""
    ensure_schema(db)
    pid = int(profile_id)
    match_id = f'wb:{int(round_id)}'
    existing = db.execute(
        'SELECT payload_json FROM match_currency_rewards_v1 WHERE match_id=? AND profile_id=?',
        (match_id, pid),
    ).fetchone()
    if existing is not None:
        return json.loads(existing[0]), []

    granted_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    day_key = day_key_vn(granted_ms / 1000.0)
    reward = {
        'mode_id': 'world_boss',
        'result': 'win',
        'day_key': day_key,
        'round_id': int(round_id),
        'xu_khoa': WORLD_BOSS_XU_KHOA,
        'golden': 0,
        'exp': 0,
        'first_win_bonus': 0,
        'mvp_bonus': 0,
    }
    db.execute(
        'INSERT INTO match_currency_rewards_v1('
        'match_id,profile_id,mode_id,day_key,result,xu_khoa,golden,exp,'
        'first_win_bonus,mvp_bonus,payload_json,granted_ms'
        ') VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
        (
            match_id,
            pid,
            'world_boss',
            day_key,
            'win',
            WORLD_BOSS_XU_KHOA,
            0,
            0,
            0,
            0,
            _json(reward),
            granted_ms,
        ),
    )
    _, packets = credit_wallet(db, pid, xu_khoa=WORLD_BOSS_XU_KHOA)
    return reward, packets
