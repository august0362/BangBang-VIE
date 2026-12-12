"""Durable server telemetry: maintenance state, live/historical player counts & tank win rates."""
from __future__ import annotations

import json
import time

from bangbang.persistence import storage
from bangbang.services import account_lifecycle
from bangbang.services import reward_icons

DEFAULT_MAINTENANCE_MESSAGE = 'Server đang bảo trì tạm thời. Vui lòng quay lại sau.'
RETENTION_SECONDS = 30 * 86400
MAX_CHART_POINTS = 240
_OFFLINE_MAINTENANCE_BYPASS = False


def set_offline_maintenance_bypass(enabled: bool) -> None:
    """Bypass persisted maintenance mode in memory when offline auto-login is active."""
    global _OFFLINE_MAINTENANCE_BYPASS
    _OFFLINE_MAINTENANCE_BYPASS = bool(enabled)


def _ensure_tables(db) -> None:
    db.execute(
        'CREATE TABLE IF NOT EXISTS server_control_state_v1 ('
        'key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at INTEGER NOT NULL)'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS server_player_samples_v1 ('
        'ts_ms INTEGER PRIMARY KEY, online_count INTEGER NOT NULL, '
        'in_battle_count INTEGER NOT NULL, active_rooms INTEGER NOT NULL)'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS tank_match_stats_v1 ('
        'match_uuid TEXT NOT NULL, slot_index INTEGER NOT NULL, '
        'ended_ms INTEGER NOT NULL, map_id INTEGER NOT NULL, ranked INTEGER NOT NULL, '
        'is_bot INTEGER NOT NULL, tank_id INTEGER NOT NULL, camp INTEGER NOT NULL, '
        'outcome TEXT NOT NULL, kills INTEGER NOT NULL, deaths INTEGER NOT NULL, '
        'assists INTEGER NOT NULL, PRIMARY KEY(match_uuid, slot_index))'
    )
    db.execute('CREATE INDEX IF NOT EXISTS idx_tank_stats_ended ON tank_match_stats_v1(ended_ms)')
    db.execute('CREATE INDEX IF NOT EXISTS idx_tank_stats_tank ON tank_match_stats_v1(tank_id)')


def initialize(path=None) -> None:
    with storage.connection(path, write=True) as db:
        _ensure_tables(db)


def get_maintenance(*, db=None, path=None) -> dict:
    default = {
        'enabled': False,
        'message': DEFAULT_MAINTENANCE_MESSAGE,
        'allow_admin': True,
        'updated_at': 0,
    }
    if _OFFLINE_MAINTENANCE_BYPASS:
        return default
    if db is None:
        with storage.connection(path) as opened:
            return get_maintenance(db=opened)
    if not account_lifecycle.has_table(db, 'server_control_state_v1'):
        return default
    row = db.execute(
        "SELECT value_json, updated_at FROM server_control_state_v1 WHERE key='maintenance_v1'"
    ).fetchone()
    if row is None:
        return default
    try:
        data = json.loads(row['value_json'])
    except (TypeError, ValueError):
        return default
    if not isinstance(data, dict):
        return default
    return {
        'enabled': bool(data.get('enabled', False)),
        'message': str(data.get('message') or DEFAULT_MAINTENANCE_MESSAGE).strip() or DEFAULT_MAINTENANCE_MESSAGE,
        'allow_admin': bool(data.get('allow_admin', True)),
        'updated_at': int(row['updated_at'] or 0),
    }


def set_maintenance(
    enabled: bool,
    message: str = '',
    allow_admin: bool = True,
    *,
    db=None,
    path=None,
) -> dict:
    clean_msg = str(message or '').strip()[:300] or DEFAULT_MAINTENANCE_MESSAGE
    now = int(time.time())
    payload = {
        'enabled': bool(enabled),
        'message': clean_msg,
        'allow_admin': bool(allow_admin),
    }
    if db is None:
        with storage.connection(path, write=True) as opened:
            _ensure_tables(opened)
            opened.execute(
                'INSERT INTO server_control_state_v1(key,value_json,updated_at) VALUES(?,?,?) '
                'ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at',
                ('maintenance_v1', json.dumps(payload, ensure_ascii=False), now),
            )
            return dict(payload, updated_at=now)
    _ensure_tables(db)
    db.execute(
        'INSERT INTO server_control_state_v1(key,value_json,updated_at) VALUES(?,?,?) '
        'ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at',
        ('maintenance_v1', json.dumps(payload, ensure_ascii=False), now),
    )
    return dict(payload, updated_at=now)


def record_player_sample(
    online_count: int,
    in_battle_count: int = 0,
    active_rooms: int = 0,
    *,
    ts_ms: int | None = None,
    db=None,
    path=None,
) -> dict:
    stamp_ms = int(time.time() * 1000) if ts_ms is None else int(ts_ms)
    cutoff_ms = stamp_ms - RETENTION_SECONDS * 1000
    online = max(0, int(online_count))
    battle = max(0, int(in_battle_count))
    rooms = max(0, int(active_rooms))
    if db is None:
        with storage.connection(path, write=True) as opened:
            return record_player_sample(
                online, battle, rooms, ts_ms=stamp_ms, db=opened
            )
    _ensure_tables(db)
    db.execute(
        'INSERT INTO server_player_samples_v1(ts_ms,online_count,in_battle_count,active_rooms) '
        'VALUES(?,?,?,?) ON CONFLICT(ts_ms) DO UPDATE SET '
        'online_count=excluded.online_count,in_battle_count=excluded.in_battle_count,'
        'active_rooms=excluded.active_rooms',
        (stamp_ms, online, battle, rooms),
    )
    db.execute('DELETE FROM server_player_samples_v1 WHERE ts_ms<?', (cutoff_ms,))
    return {'ts_ms': stamp_ms, 'online': online, 'in_battle': battle, 'rooms': rooms}


def player_history(
    window_seconds: int = 3600,
    *,
    live_online: int | None = None,
    db=None,
    path=None,
) -> dict:
    window = max(300, min(RETENTION_SECONDS, int(window_seconds)))
    if db is None:
        with storage.connection(path) as opened:
            return player_history(window, live_online=live_online, db=opened)
    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - window * 1000
    samples = []
    if account_lifecycle.has_table(db, 'server_player_samples_v1'):
        rows = db.execute(
            'SELECT ts_ms, online_count, in_battle_count, active_rooms '
            'FROM server_player_samples_v1 WHERE ts_ms>=? ORDER BY ts_ms ASC',
            (cutoff_ms,),
        ).fetchall()
        samples = [
            {
                'ts_ms': int(r['ts_ms']),
                'online': int(r['online_count']),
                'in_battle': int(r['in_battle_count']),
                'rooms': int(r['active_rooms']),
            }
            for r in rows
        ]
    raw_count = len(samples)
    if len(samples) > MAX_CHART_POINTS:
        step = len(samples) / MAX_CHART_POINTS
        downsampled = []
        for idx in range(MAX_CHART_POINTS):
            start = int(idx * step)
            end = max(start + 1, int((idx + 1) * step))
            bucket = samples[start:end]
            peak_pt = max(bucket, key=lambda p: p['online'])
            last_pt = bucket[-1]
            downsampled.append({
                'ts_ms': last_pt['ts_ms'],
                'online': peak_pt['online'],
                'in_battle': max(p['in_battle'] for p in bucket),
                'rooms': max(p['rooms'] for p in bucket),
            })
        samples = downsampled
    values = [s['online'] for s in samples]
    if live_online is not None:
        values.append(int(live_online))
    current = int(live_online) if live_online is not None else (samples[-1]['online'] if samples else 0)
    peak = max(values) if values else 0
    avg = round(sum(values) / len(values), 1) if values else 0.0
    return {
        'window_seconds': window,
        'current': current,
        'peak': peak,
        'average': avg,
        'sample_count': raw_count,
        'samples': samples,
    }


def _infer_winner_camp(summary: dict, profile_id: int | None = None) -> int:
    if 'winner_camp' in summary and summary['winner_camp'] is not None:
        return int(summary['winner_camp'])
    outcome = summary.get('outcome')
    if outcome == 'draw':
        return 0
    roster = summary.get('roster') or []
    camps = {int(r.get('camp', 0)) for r in roster if int(r.get('camp', 0)) > 0}
    actor = None
    if profile_id is not None:
        actor = next(
            (r for r in roster if not r.get('bot') and int(r.get('account_id', 0)) == int(profile_id)),
            None,
        )
    if actor is None:
        actor = next((r for r in roster if not r.get('bot')), None)
    if actor is None or not actor.get('camp'):
        return 0
    actor_camp = int(actor['camp'])
    if outcome == 'win':
        return actor_camp
    if outcome == 'loss':
        other = [c for c in camps if c != actor_camp]
        return other[0] if len(other) == 1 else (2 if actor_camp == 1 else 1)
    return 0


def record_match_result(db, summary: dict, *, profile_id: int | None = None) -> None:
    if not isinstance(summary, dict) or not summary.get('match_uuid'):
        return
    _ensure_tables(db)
    match_uuid = str(summary['match_uuid'])
    ended_sec = int(summary.get('ended_at') or time.time())
    ended_ms = ended_sec * 1000
    map_id = int(summary.get('map_id') or 0)
    ranked = 1 if summary.get('ranked') else 0
    winner_camp = _infer_winner_camp(summary, profile_id=profile_id)
    for slot_index, row in enumerate(summary.get('roster') or ()):
        camp = int(row.get('camp') or 0)
        tank_id = int(row.get('tank_id') or 0)
        if tank_id <= 0:
            continue
        outcome = 'draw' if not winner_camp else ('win' if camp == winner_camp else 'loss')
        db.execute(
            'INSERT OR IGNORE INTO tank_match_stats_v1 '
            '(match_uuid,slot_index,ended_ms,map_id,ranked,is_bot,tank_id,camp,outcome,kills,deaths,assists) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (
                match_uuid,
                slot_index,
                ended_ms,
                map_id,
                ranked,
                1 if row.get('bot') else 0,
                tank_id,
                camp,
                outcome,
                int(row.get('kills') or 0),
                int(row.get('deaths') or 0),
                int(row.get('assists') or 0),
            ),
        )


def backfill_from_match_history(db) -> int:
    _ensure_tables(db)
    marker = db.execute(
        "SELECT 1 FROM server_control_state_v1 WHERE key='tank_stats_backfilled_v1'"
    ).fetchone()
    if marker is not None:
        return 0
    if not account_lifecycle.has_table(db, 'match_history'):
        return 0
    imported = 0
    for row in db.execute('SELECT profile_id, summary FROM match_history ORDER BY ended_ms ASC'):
        try:
            summary = json.loads(row['summary'])
        except (TypeError, ValueError):
            continue
        record_match_result(db, summary, profile_id=int(row['profile_id']))
        imported += 1
    db.execute(
        'INSERT INTO server_control_state_v1(key,value_json,updated_at) VALUES(?,?,?) '
        'ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at',
        ('tank_stats_backfilled_v1', json.dumps({'imported': imported}), int(time.time())),
    )
    return imported


def tank_winrates(
    db=None,
    *,
    include_bots: bool = False,
    ranked_only: bool = False,
    days: int = 0,
    query: str = '',
    path=None,
) -> dict:
    if db is None:
        with storage.connection(path, write=True) as opened:
            backfill_from_match_history(opened)
            return tank_winrates(
                opened,
                include_bots=include_bots,
                ranked_only=ranked_only,
                days=days,
                query=query,
            )
    if not account_lifecycle.has_table(db, 'tank_match_stats_v1'):
        return {'total_matches': 0, 'total_picks': 0, 'rows': []}
    from bangbang.services.bot_setup_service import AI_TANKS

    where = []
    params: list[object] = []
    if not include_bots:
        where.append('is_bot=0')
    if ranked_only:
        where.append('ranked=1')
    if days and int(days) > 0:
        where.append('ended_ms>=?')
        params.append(int((time.time() - int(days) * 86400) * 1000))
    clause = ('WHERE ' + ' AND '.join(where)) if where else ''
    total_matches = int(
        db.execute(f'SELECT COUNT(DISTINCT match_uuid) FROM tank_match_stats_v1 {clause}', params).fetchone()[0]
    )
    grouped = db.execute(
        f'SELECT tank_id, '
        f'COUNT(*) AS games, '
        f"SUM(CASE WHEN outcome='win' THEN 1 ELSE 0 END) AS wins, "
        f"SUM(CASE WHEN outcome='loss' THEN 1 ELSE 0 END) AS losses, "
        f"SUM(CASE WHEN outcome='draw' THEN 1 ELSE 0 END) AS draws, "
        f'AVG(kills) AS avg_kills, AVG(deaths) AS avg_deaths, AVG(assists) AS avg_assists '
        f'FROM tank_match_stats_v1 {clause} GROUP BY tank_id',
        params,
    ).fetchall()
    total_picks = sum(int(r['games']) for r in grouped)
    q_norm = str(query or '').strip().casefold()
    rows = []
    for r in grouped:
        tank_id = int(r['tank_id'])
        games = int(r['games'])
        wins = int(r['wins'] or 0)
        losses = int(r['losses'] or 0)
        draws = int(r['draws'] or 0)
        tank_name = AI_TANKS.get(tank_id, f'Tank {tank_id}')
        if q_norm and q_norm not in tank_name.casefold() and q_norm not in str(tank_id):
            continue
        win_rate = round(wins * 100.0 / games, 1) if games else 0.0
        pick_rate = round(games * 100.0 / total_picks, 1) if total_picks else 0.0
        if games < 5:
            tag = 'sample'
        elif win_rate >= 56.0:
            tag = 'strong'
        elif win_rate <= 44.0:
            tag = 'weak'
        else:
            tag = 'balanced'
        rows.append({
            'tank_id': tank_id,
            'tank_name': tank_name,
            'icon_url': reward_icons.resolve_tank_icon(tank_id),
            'games': games,
            'wins': wins,
            'losses': losses,
            'draws': draws,
            'win_rate': win_rate,
            'pick_rate': pick_rate,
            'avg_kills': round(float(r['avg_kills'] or 0.0), 1),
            'avg_deaths': round(float(r['avg_deaths'] or 0.0), 1),
            'avg_assists': round(float(r['avg_assists'] or 0.0), 1),
            'balance_tag': tag,
        })
    rows.sort(key=lambda item: (-item['games'], -item['win_rate'], item['tank_name'].casefold()))
    return {'total_matches': total_matches, 'total_picks': total_picks, 'rows': rows}
