"""Fresh-start character & admin loadout builder for Bang Bang VIE builds."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import time
import uuid

from bangbang.application.paths import ROOT
from bangbang.persistence import storage
from bangbang.persistence.roster_policy import (
    ensure_active_selected_tank,
    is_retired_tank,
    resolve_active_tank_record,
)
from bangbang.persistence.storage_import import GARAGE_FIELDS, tank_instance_payload
from bangbang.services import mail_rewards, starter_appearance

CONFIG_FILE = ROOT / 'config' / 'vie_starter.json'
TANK_REVOKE = 'tank_revoke_v1'
REVOKED_TANKS = 'tank_revoke_backup_v1'


def load_active_profile(db) -> dict | None:
    """Return active starter profile dict from SQLite settings or env JSON, or None for legacy/dev."""
    row = db.execute("SELECT value FROM settings WHERE name='starter_profile_v1'").fetchone()
    if row is not None:
        try:
            data = json.loads(row[0])
            if isinstance(data, dict) and data.get('mode'):
                return data
        except (TypeError, ValueError):
            pass
    env_path = os.environ.get('BB_STARTER_PROFILE', '').strip()
    if env_path:
        path = Path(env_path)
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(data, dict) and data.get('mode'):
                    return data
            except (OSError, ValueError):
                pass
    return None


def _safe_active_profile(db=None) -> dict | None:
    try:
        if db is None:
            with storage.connection() as opened:
                return load_active_profile(opened)
        return load_active_profile(db)
    except Exception:
        return None


def default_bot_level(db=None) -> int:
    """Return default PvP bot tank level (1..6); 1 for fresh_test online profile, 5 for dev."""
    cfg = _safe_active_profile(db)
    if not cfg:
        return 5
    try:
        return max(1, min(6, int(cfg.get('bot_tank_level', 1))))
    except (TypeError, ValueError):
        return 1


def default_bot_char_level(db=None) -> int:
    """Return default bot character level (1 for fresh_test online profile, 36 for dev)."""
    cfg = _safe_active_profile(db)
    if not cfg:
        return 36
    try:
        return max(1, int(cfg.get('bot_char_level', 1)))
    except (TypeError, ValueError):
        return 1


def competitive_tank_level(db=None) -> int | None:
    """Return standard competitive tank level override if configured by starter_profile_v1."""
    cfg = _safe_active_profile(db)
    if not cfg or cfg.get('competitive_tank_level') is None:
        return None
    try:
        return max(1, min(6, int(cfg['competitive_tank_level'])))
    except (TypeError, ValueError):
        return None


def _skin_item_record(template_id: int, slot: int, now: int) -> dict:
    from bangbang.services import inventory_service as inventory
    item = dict.fromkeys(inventory.FIELDS, 0)
    item.update(
        uuid='skin-' + uuid.uuid4().hex,
        template_id=int(template_id),
        count=1,
        slot_no=int(slot),
        create_time=now,
        ext_flag=1,
        level=0,
    )
    return item


def starter_tank_ids(db, profile_cfg: dict, *, is_admin: bool = False) -> list[int]:
    """Tanks every character owns under this profile."""
    from bangbang.services.bot_setup_service import AI_TANKS

    levels = {
        (int(r['nTankId']), int(r['nLevel']))
        for r in mail_rewards.rows(db, 'TankUpTemplate_table.xml')
        if r.get('nTankId') and r.get('nLevel')
    }
    unlock_all = is_admin or bool(profile_cfg.get('unlock_all_active_tanks_lv1', True))
    candidates = AI_TANKS if unlock_all else profile_cfg.get('starter_tank_ids') or [10000019]
    tank_ids = [
        int(tid) for tid in candidates
        if not is_retired_tank(tid) and int(tid) not in storage.DEFERRED_TANKS and (int(tid), 1) in levels
    ]
    return tank_ids or [10000019]


def new_tank_record(db, ident: int, tank_id: int, now: int) -> dict:
    from bangbang.services.tank_skins import base_external

    tank = {field: '' if fmt == 's' else 0 for field, fmt in GARAGE_FIELDS}
    tank.update(
        uuid=f'char-{ident}-tank-{tank_id}',
        tank_id=int(tank_id),
        level=1,
        cont_type=0,
        own_time=now,
    )
    tank['external_id'] = int(base_external(tank, db))
    tank_instance_payload(tank)
    return tank


def grant_missing_tanks(db) -> int:
    """Give existing characters the tanks opened after they were created.

    Admin gets every tank; the others get the starter tanks of the profile. Runs at every start inside the caller's write transaction. Only adds level 1
    rows, so owned tanks, the selected tank and star totals never change.
    """
    from bangbang.services.admin_perks import admin_username

    profile_cfg = load_active_profile(db)
    if profile_cfg is None:
        return 0
    admin = admin_username(db)
    wanted = {flag: starter_tank_ids(db, profile_cfg, is_admin=flag) for flag in (False, True)}
    now, granted = int(time.time()), 0
    for ident, username in [tuple(r) for r in db.execute('SELECT profile_id,username FROM characters')]:
        saved = [tuple(r) for r in db.execute(
            'SELECT tank_id,ordinal FROM garage WHERE profile_id=?', (ident,))]
        owned = {int(tank_id) for tank_id, _ in saved}
        ordinal = max((int(n) for _, n in saved), default=-1) + 1
        for tank_id in wanted[username == admin]:
            if tank_id in owned:
                continue
            tank = new_tank_record(db, ident, tank_id, now)
            db.execute('INSERT INTO garage(profile_id,ordinal,uuid,tank_id,data) VALUES (?,?,?,?,?)',
                       (ident, ordinal, tank['uuid'], tank_id,
                        json.dumps(tank, ensure_ascii=False, separators=(',', ':'))))
            ordinal += 1
            granted += 1
    return granted


def revoke_tanks(db) -> int:
    """Chạy một lần: người chơi chỉ còn các tank khởi đầu, admin và người được giữ thì không đổi.

    Danh sách nằm trong mục ``tank_revoke_v1`` của ``config/vie_starter.json``. Thiếu mục này
    hoặc database không có hồ sơ khởi đầu thì không làm gì. Tank bị thu hồi được chép vào bảng
    ``tank_revoke_backup_v1`` trước khi xoá, lấy lại bằng ``restore_revoked_tanks``.
    """
    from bangbang.services.admin_perks import admin_username

    if db.execute('SELECT 1 FROM settings WHERE name=?', (TANK_REVOKE,)).fetchone():
        return 0
    profile_cfg = load_active_profile(db)
    if profile_cfg is None:
        return 0
    try:
        config = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
        keepers = {str(name).casefold() for name in config[TANK_REVOKE]['keep']}
        starters = [int(tid) for tid in config['starter_tank_ids']]
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    if not starters:
        return 0
    profile_cfg.update(unlock_all_active_tanks_lv1=False, starter_tank_ids=starters)
    db.execute('INSERT INTO settings(name,value) VALUES (?,?) '
               'ON CONFLICT(name) DO UPDATE SET value=excluded.value',
               ('starter_profile_v1', json.dumps(profile_cfg, ensure_ascii=False)))
    db.execute(f'CREATE TABLE IF NOT EXISTS {REVOKED_TANKS} ('
               'profile_id INTEGER NOT NULL,ordinal INTEGER NOT NULL,uuid TEXT NOT NULL,'
               'tank_id INTEGER NOT NULL,data TEXT NOT NULL,PRIMARY KEY(profile_id,uuid))')
    keepers.add(admin_username(db).casefold())
    kept = set(starter_tank_ids(db, profile_cfg))
    targets, removed = [], 0
    for ident, username in [tuple(r) for r in db.execute('SELECT profile_id,username FROM characters')]:
        if username.casefold() in keepers:
            continue
        gone = [tuple(r) for r in db.execute(
            'SELECT profile_id,ordinal,uuid,tank_id,data FROM garage WHERE profile_id=? ORDER BY ordinal', (ident,))
            if int(r[3]) not in kept]
        for row in gone:
            db.execute(f'INSERT INTO {REVOKED_TANKS}(profile_id,ordinal,uuid,tank_id,data) VALUES (?,?,?,?,?)', row)
            db.execute('DELETE FROM garage WHERE profile_id=? AND uuid=?', (ident, row[2]))
        if gone:
            targets.append((ident, {row[2] for row in gone}))
            removed += len(gone)
    grant_missing_tanks(db)
    for ident, uuids in targets:
        _repair_owner(db, ident, uuids)
    db.execute('INSERT INTO settings(name,value) VALUES (?,?)', (TANK_REVOKE, str(int(time.time()))))
    return removed


def _repair_owner(db, ident: int, removed: set[str] | frozenset = frozenset()) -> None:
    """Sửa tank đang chọn và số sao sau khi danh sách tank của một người đổi."""
    from bangbang.services import military_rank

    records = [json.loads(r[0]) for r in db.execute(
        'SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal', (ident,))]
    state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (ident,)).fetchone()[0])
    picked = state.get('match_tank_uuid') or state.get('selected_tank_uuid')
    if picked in removed or int(state.get('tank_id') or 0) not in {int(r['tank_id']) for r in records}:
        # Trận hoặc phòng đang lưu còn dùng tank vừa bị thu hồi.
        for key in ('match_tank_uuid', 'tank_selection', 'multiplayer_room_id', 'multiplayer_object_id'):
            state.pop(key, None)
        state['room'] = state['battle'] = None
        db.execute('UPDATE worlds SET arena=NULL WHERE profile_id=?', (ident,))
    ensure_active_selected_tank(state, records)
    stars = military_rank.count_stars(records)
    military_rank.record_stars(db, ident, stars)
    state['military_star'] = stars
    db.execute('UPDATE worlds SET state=? WHERE profile_id=?',
               (json.dumps(state, ensure_ascii=False, separators=(',', ':')), ident))


def restore_revoked_tanks(db, usernames=None) -> int:
    """Trả lại tank đã thu hồi, mọi người hoặc chỉ các tên trong ``usernames``.

    Chạy trong giao dịch ghi của nơi gọi. Tank người chơi đã có lại thì giữ bản đang dùng.
    """
    if not storage.table_exists(db, REVOKED_TANKS):
        return 0
    wanted = None if usernames is None else {str(name).casefold() for name in usernames}
    restored = 0
    for ident, username in [tuple(r) for r in db.execute('SELECT profile_id,username FROM characters')]:
        if wanted is not None and username.casefold() not in wanted:
            continue
        saved = [tuple(r) for r in db.execute(
            f'SELECT uuid,tank_id,data FROM {REVOKED_TANKS} WHERE profile_id=? ORDER BY ordinal', (ident,))]
        if not saved:
            continue
        current = [tuple(r) for r in db.execute(
            'SELECT tank_id,ordinal FROM garage WHERE profile_id=?', (ident,))]
        owned = {int(tank_id) for tank_id, _ in current}
        ordinal = max((int(n) for _, n in current), default=-1) + 1
        for tank_uuid, tank_id, data in saved:
            if int(tank_id) not in owned:
                db.execute('INSERT INTO garage(profile_id,ordinal,uuid,tank_id,data) VALUES (?,?,?,?,?)',
                           (ident, ordinal, tank_uuid, tank_id, data))
                ordinal += 1
                restored += 1
        db.execute(f'DELETE FROM {REVOKED_TANKS} WHERE profile_id=?', (ident,))
        _repair_owner(db, ident)
    return restored


def build_fresh_character_data(
    db,
    ident: int,
    display_name: str,
    profile_cfg: dict,
    seed: dict,
    *,
    is_admin: bool = False,
) -> tuple[dict, list[dict], list[dict], list[int]]:
    """Build (world_state, garage_tanks, skin_items, currency) for a fresh player or admin."""
    now = int(time.time())
    catalog = mail_rewards.catalog(db)

    admin_cfg = profile_cfg.get('admin_account') or {}
    player_level = int(profile_cfg.get('player_level', 1))
    currency = [int(x) for x in (profile_cfg.get('currency') or [0, 5000, 2000, 0, 0, 0])]

    if len(currency) < 6:
        currency = (currency + [0] * 6)[:6]

    records = [new_tank_record(db, ident, tid, now)
               for tid in starter_tank_ids(db, profile_cfg, is_admin=is_admin)]

    state = deepcopy(seed['state'])
    state.update(
        char_id=ident,
        char_uuid=f'multiplayer-char-{ident}',
        name=display_name,
        level=player_level,
        exp=0,
        room=None,
        battle=None,
        avatar=starter_appearance.ASH,
        decorate_id=0,
        crystal_build={},
        military_build={},
        military_star=0,
        guild_build={},
        booster_build={},
        booster_attack=0,
    )

    selected = resolve_active_tank_record(state, records) or records[0]
    for r in records:
        r['ext_flag'] = (int(r.get('ext_flag', 0)) & ~2) | (2 if r is selected else 0)
    state['selected_tank_uuid'] = selected['uuid']
    state['tank_id'] = int(selected['tank_id'])
    state['tank_level'] = int(selected.get('level', 1))
    state['tank_strength'] = int(selected.get('stth_level', 0))
    state['tank_ext'] = int(selected.get('external_id', 0))
    state['halo_id'] = int(selected.get('halo_id', 0))
    state['skin_frame_type'] = int(selected.get('skin_frame_type', 0))

    skin_capacity = int(mail_rewards.CAPACITIES.get(6, 512))
    if is_admin and admin_cfg.get('unlock_all_ready_skins', True):
        skin_ids = [int(r['id']) for r in catalog.values() if r.get('category') == 'skin']
    else:
        allowed_skins = {int(r['id']) for r in catalog.values() if r.get('category') == 'skin'}
        skin_ids = [
            int(sid) for sid in (profile_cfg.get('starter_skin_item_ids') or ())
            if int(sid) in allowed_skins
        ]
    skins = [
        _skin_item_record(sid, idx, now)
        for idx, sid in enumerate(skin_ids[:skin_capacity])
    ]
    return state, records, skins, currency
