"""Account-owned characters and native AUTH/GATE identity.

Shared templates stay global; mutable data is scoped by storage.for_profile.
Migration preserves Vua36 byte-for-byte and records an immutable starter seed.
"""
from copy import deepcopy
import json
import secrets
import struct
import threading
import time
import uuid

from bangbang.persistence import storage
from bangbang.persistence.roster_policy import (
    is_retired_tank,
    resolve_active_tank_record,
    retired_skin_item_ids,
)
from bangbang.services import starter_appearance
from bangbang.services import account_lifecycle
from bangbang.services import admin_perks

_sessions = {}
_locks = {}
_guard = threading.Lock()


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def initialize():
    from bangbang.services import inventory_service as inventory
    from bangbang.services import cosmetic_shop_service as cosmetic_shop
    from bangbang.services import crystal_service as crystals
    inventory.initialize()
    cosmetic_shop.initialize()
    crystals.initialize()
    with storage.connection(write=True) as db:
        # Approved 15/10: keep all 79 existing Vua36 items and expose 90 slots.
        db.execute('INSERT INTO settings(name,value) VALUES (?,?) ON CONFLICT(name) DO NOTHING',
                   (f'inventory_slots:{storage.PROFILE_ID}', '90'))
        db.execute('CREATE TABLE IF NOT EXISTS characters ('
                   'profile_id INTEGER PRIMARY KEY REFERENCES worlds(profile_id),'
                   'username TEXT UNIQUE NOT NULL REFERENCES users(username))')
        from bangbang.services import military_rank
        military_rank.initialize_ranking(db)
        admin_perks.reset_vip(db)
        from bangbang.services import starter_profile
        starter_profile.revoke_tanks(db)
        starter_profile.grant_missing_tanks(db)
        if db.execute("SELECT 1 FROM settings WHERE name='character_seed_v1'").fetchone():
            return
        if db.execute('SELECT 1 FROM characters WHERE profile_id=?', (storage.PROFILE_ID,)).fetchone():
            return
        if not db.execute('SELECT 1 FROM users WHERE username=?', ('danchoi36',)).fetchone():
            raise RuntimeError('Approved legacy owner danchoi36 is missing; migration stopped')
        db.execute('INSERT INTO characters VALUES (?,?)', (storage.PROFILE_ID, 'danchoi36'))
        state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?',
                                     (storage.PROFILE_ID,)).fetchone()[0])
        records = [json.loads(r[0]) for r in db.execute(
            'SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal', (storage.PROFILE_ID,))]
        seed = dict(state=state, tanks=records, skins=inventory.load(db).get('6', []),
                    currency=cosmetic_shop.snapshot(db)['currency'])
        # Seed is fixed at migration, never copied again from a player's later progress.
        db.execute('INSERT INTO settings VALUES (?,?)', ('character_seed_v1', _json(seed)))


def for_username(username, db=None):
    if db is None:
        with account_lifecycle.account_lock(username), storage.connection(write=True) as opened:
            return for_username(username, opened)
    reason = account_lifecycle.block_reason(db, username)
    if reason:
        raise ValueError(reason)
    row = db.execute('SELECT profile_id FROM characters WHERE username=?', (username,)).fetchone()
    if row:
        return int(row[0])
    if not db.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
        raise ValueError('Tài khoản không tồn tại.')
    row = db.execute('SELECT value FROM settings WHERE name=?', ('character_seed_v1',)).fetchone()
    if row is None:
        raise RuntimeError('Character migration has not been installed')
    seed = json.loads(row[0])
    ident = account_lifecycle.next_profile_id(db)
    from bangbang.services import starter_profile
    display_name = username
    if storage.table_exists(db, 'player_names_v1'):
        name_row = db.execute('SELECT display_name FROM player_names_v1 WHERE username=?', (username,)).fetchone()
        if name_row:
            display_name = name_row[0]
    active_profile = starter_profile.load_active_profile(db)
    if active_profile is not None:
        is_admin = (username == str((active_profile.get('admin_account') or {}).get('username') or 'admin'))
        state, records, skins, currency = starter_profile.build_fresh_character_data(
            db, ident, display_name, active_profile, seed, is_admin=is_admin
        )
    else:
        state = deepcopy(seed['state'])
        state.update(char_id=ident, char_uuid=f'multiplayer-char-{ident}', name=display_name,
                     room=None, battle=None, avatar=starter_appearance.ASH, decorate_id=0,
                     crystal_build={}, military_build={}, military_star=0, guild_build={},
                     booster_build={}, booster_attack=0)
        records = []
        for original in seed['tanks']:
            if is_retired_tank(original['tank_id']):
                continue
            tank = deepcopy(original)
            tank.update(uuid=f'char-{ident}-tank-{tank["tank_id"]}', crystal_scheme_id=0,
                        com_skill_id=0, war_count=0, week_war_count=0, battle_gains=0)
            records.append(tank)
        selected = resolve_active_tank_record(state, records)
        if selected is None:
            raise RuntimeError('Character seed contains no active tanks')
        state['selected_tank_uuid'] = selected['uuid']
        state['tank_id'] = int(selected['tank_id'])
        state['tank_level'] = int(selected.get('level', 1))
        state['tank_strength'] = int(selected.get('stth_level', 0))
        state['tank_ext'] = int(selected.get('external_id', 0))
        state['halo_id'] = int(selected.get('halo_id', 0))
        state['skin_frame_type'] = int(selected.get('skin_frame_type', 0))
        item_table = db.execute(
            'SELECT sql_table FROM template_sources WHERE filename=?',
            ('ItemTemplate_table.xml',),
        ).fetchone()
        item_rows = (
            [dict(row) for row in db.execute('SELECT * FROM ' + storage.quote(item_table[0]))]
            if item_table is not None
            else ()
        )
        retired_skins = retired_skin_item_ids(item_rows)
        skins = [deepcopy(item) for item in seed['skins'] if int(item.get('template_id') or 0) not in retired_skins]
        for item in skins:
            item['uuid'] = 'skin-' + uuid.uuid4().hex
        currency = seed['currency']
    state['vip_level'] = admin_perks.ADMIN_VIP if username == admin_perks.admin_username(db) else 0
    db.execute('INSERT INTO worlds(profile_id,state) VALUES (?,?)', (ident, _json(state)))
    db.execute('INSERT INTO characters VALUES (?,?)', (ident, username))
    db.executemany('INSERT INTO garage VALUES (?,?,?,?,?)',
                   ((ident, i, t['uuid'], t['tank_id'], _json(t)) for i, t in enumerate(records)))
    from bangbang.services import military_rank
    military_rank.record_stars(db, ident, military_rank.count_stars(records))
    settings = {'inventory': {'6': skins, '10': [], '2': [], '3': [],
                             '4': [starter_appearance.new_item(ident)], '7': []},
                'cosmetic_shop_profile': dict(avatar=starter_appearance.ASH, decorate=0, currency=currency),
                starter_appearance.marker_key(ident): starter_appearance.receipt(ident, equipped=True, added=True),
                'crystal_profile': {'boards': {str(i): {'name': '', 'items': [0]*30} for i in (1, 2)},
                                    'rolls': [0, 0]}}
    db.executemany('INSERT INTO settings VALUES (?,?)',
                   ((storage.setting_key(k, ident), _json(v)) for k, v in settings.items()))
    return ident


def pstr(text):
    raw = text.encode('utf8')
    return struct.pack('<H', len(raw)) + raw


def read_string(data, offset):
    size, = struct.unpack_from('<H', data, offset)
    end = offset + 2 + size
    if end > len(data):
        raise ValueError('Truncated login request')
    return data[offset+2:end].decode('utf8'), end


def login(payload):
    """C51 carries web userId/accessToken in name/passwd, not a raw password."""
    values, pos = [], 1
    for _ in range(8):
        value, pos = read_string(payload, pos)
        values.append(value)
    name, token = values[:2]
    with account_lifecycle.account_lock(name):
        return _login_identity(name, token)


def _login_identity(name, token):
    from bangbang.services.auth_service import Store
    import os
    store = Store(require_access_key=os.environ.get('BB_REQUIRE_ACCESS_KEY') == '1',
                  account_auth=os.environ.get('BB_ACCOUNT_AUTH') == '1')
    rec = store.session_from_token(token, expected_username=name)
    if rec is None or not secrets.compare_digest(name.encode('utf-8'), rec['username'].encode('utf-8')):
        raise ValueError('Phiên đăng nhập hết hạn. Hãy đăng nhập lại trên web.')
    ident = for_username(name)
    with storage.connection(write=True) as db:
        if admin_perks.is_admin(db, ident):
            admin_perks.refill_materials(db, ident)
    expires = int(time.time()) + 3600
    with _guard:
        expired = [k for k, v in _sessions.items() if v[1] < time.time()]
        for key in expired:
            del _sessions[key]
        key = secrets.randbits(32)
        while not key or key in _sessions:
            key = secrets.randbits(32)
        _sessions[key] = (ident, expires, name, rec['cookie'])
    return struct.pack('<4I', key, expires, 1, ident)


def bind(payload):
    key, ident = struct.unpack_from('<II', payload)
    with _guard:
        rec = _sessions.get(key)
    if not rec or rec[0] != ident or rec[1] < time.time():
        raise ValueError('Phiên game không hợp lệ. Hãy đăng nhập lại.')
    from bangbang.services.auth_service import Store
    import os
    store = Store(require_access_key=os.environ.get('BB_REQUIRE_ACCESS_KEY') == '1',
                  account_auth=os.environ.get('BB_ACCOUNT_AUTH') == '1')
    web = store.session_from_cookie(rec[3])
    if not web or web['username'] != rec[2]:
        raise ValueError('Phiên game đã bị thu hồi. Hãy đăng nhập lại.')
    return ident, key


def native_session_exists(game_token):
    with _guard:
        return game_token in _sessions


def invalidate_web_sessions(*, username=None, cookie=None):
    with _guard:
        doomed = [token for token, session in _sessions.items()
                  if (username is not None and session[2] == username) or
                  (cookie is not None and session[3] == cookie)]
        for token in doomed:
            del _sessions[token]


def acquire(ident, game_token=None):
    with _guard:
        lock = _locks.setdefault(ident, threading.Lock())
    if not lock.acquire(blocking=False):
        raise ValueError('Nhân vật đang mở ở phiên khác. Hãy đóng phiên cũ trước.')
    if game_token is not None:
        # An admin reset/delete may run after bind() but before this lock was
        # obtained.  It revokes native tokens while holding the same lock.
        with _guard:
            rec = _sessions.get(game_token)
        if not rec or rec[0] != ident or rec[1] < time.time():
            lock.release()
            raise ValueError('Phiên game đã bị thu hồi. Hãy đăng nhập lại.')
    return lock


def invalidate_profile_sessions(ident):
    """Caller holds the profile lock and the username lifecycle lock."""
    with _guard:
        for key in [key for key, value in _sessions.items() if value[0] == ident]:
            del _sessions[key]


def profile_is_online(ident):
    with _guard:
        lock = _locks.get(ident)
        return bool(lock and lock.locked())


def online_profile_ids():
    with _guard:
        return [int(ident) for ident, lock in _locks.items() if lock.locked()]


def validate_enter(payload, state):
    char, pos = read_string(payload, 0)
    _, pos = read_string(payload, pos)
    ident, = struct.unpack_from('<I', payload, pos)
    _, pos = read_string(payload, pos + 4)  # m_strEnterKey
    struct.unpack_from('<h', payload, pos)  # m_bIsFirstLogin; native tail padding is allowed.
    # GameTool.requestEnterWorld sets the UUID but leaves m_accountId at its
    # uint default (0). C54 already bound this connection to the authenticated
    # profile. Still reject another UUID or an explicitly conflicting account.
    if char != state['char_uuid'] or ident not in (0, state['char_id']):
        raise ValueError('Nhân vật không thuộc phiên đăng nhập.')


def login_payload(mid, body, state):
    if mid == 1005:
        return struct.pack('<II', state['char_id'], state.get('game_token', 0))
    if mid == 1016:
        # Replace only CHAR_BASIC identity; preserve the native remainder.
        _, pos = read_string(body, 126)
        _, end = read_string(body, pos)
        head = bytearray(body[:126])
        struct.pack_into('<I', head, 0, state['char_id'])
        head[4:6] = bytes((state['sex'], state['level']))
        admin_perks.write_vip(head, state)
        from bangbang.services import inventory_service as inventory
        with storage.connection() as db:
            struct.pack_into('<H', head, 118, inventory.grocery_capacity(db)-45)
        return bytes(head) + pstr(state['name']) + pstr(state['char_uuid']) + body[end:]
    return body
