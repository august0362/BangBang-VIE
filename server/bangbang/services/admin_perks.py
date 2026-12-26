"""Đặc quyền của tài khoản admin (tiền, vật liệu) và cấp VIP của từng nhân vật.

Ví admin luôn đọc ra đầy, nên tiêu bao nhiêu cũng không hết. Vật liệu được làm đầy
lại mỗi lần đăng nhập. Tên admin nằm trong ``starter_profile_v1``; không ai đăng ký
được tên này.
"""
import json
import struct
import time
import uuid

from bangbang.persistence import storage

ADMIN_VIP = 6
FULL_WALLET = 999_999_999
GROCERY_SLOTS = 150
VIP_RESET = 'vip_reset_v1'
VIP_SECONDS = 10 * 365 * 86400
# Điểm tối thiểu của từng cấp, theo assets/html5/m83_chrome_catalog.json.
VIP_POINTS = (0, 10, 250, 500, 2000, 7000, 15000, 40000, 70000, 100000, 150000)


def admin_username(db):
    from bangbang.services import starter_profile
    profile = starter_profile.load_active_profile(db) or {}
    return str((profile.get('admin_account') or {}).get('username') or 'admin')


def is_admin(db, ident=None):
    if not storage.table_exists(db, 'characters'):
        return False
    row = db.execute('SELECT username FROM characters WHERE profile_id=?',
                     (storage.profile_id() if ident is None else ident,)).fetchone()
    return row is not None and row[0] == admin_username(db)


def fill_wallet(db, profile):
    if is_admin(db):
        profile['currency'][:3] = [FULL_WALLET] * 3
    return profile


def refill_materials(db, ident):
    """Một chồng đầy cho mỗi vật liệu; các món khác trong túi giữ nguyên."""
    from bangbang.services import inventory_service as inventory
    from bangbang.services import mail_rewards
    with storage.for_profile(ident):
        db.execute('INSERT INTO settings(name,value) VALUES (?,?) '
                   'ON CONFLICT(name) DO UPDATE SET value=excluded.value',
                   (f'inventory_slots:{ident}', str(max(GROCERY_SLOTS, inventory.grocery_capacity(db)))))
        containers = inventory.load(db)
        capacities = {**mail_rewards.CAPACITIES, 2: inventory.grocery_capacity(db)}
        now = int(time.time())
        for entry in mail_rewards.catalog(db).values():
            if entry['category'] != 'material':
                continue
            bag = containers.setdefault(str(entry['container']), [])
            owned = next((item for item in bag if item['template_id'] == entry['id']), None)
            if owned:
                owned['count'] = max(owned['count'], entry['stack_max'])
                continue
            used = {item['slot_no'] for item in bag}
            slot = next((n for n in range(capacities[entry['container']]) if n not in used), None)
            if slot is None:
                continue
            item = dict.fromkeys(inventory.FIELDS, 0)
            item.update(uuid='admin-' + uuid.uuid4().hex, template_id=entry['id'], count=entry['stack_max'],
                        slot_no=slot, create_time=now, ext_flag=1)
            bag.append(item)
        inventory.save(containers, db)


def reset_vip(db):
    """Chạy một lần: chỉ admin giữ VIP, mọi nhân vật khác về VIP 0."""
    if db.execute('SELECT 1 FROM settings WHERE name=?', (VIP_RESET,)).fetchone():
        return
    for ident, raw in [tuple(row) for row in db.execute('SELECT profile_id,state FROM worlds')]:
        state = json.loads(raw)
        state['vip_level'] = ADMIN_VIP if is_admin(db, ident) else 0
        db.execute('UPDATE worlds SET state=? WHERE profile_id=?',
                   (json.dumps(state, ensure_ascii=False, separators=(',', ':')), ident))
    db.execute('INSERT INTO settings(name,value) VALUES (?,?)', (VIP_RESET, str(int(time.time()))))


def vip_fields(state):
    """Client tính cấp VIP từ hạn dùng và điểm, không nhận thẳng con số cấp."""
    level = max(0, min(int(state.get('vip_level') or 0), len(VIP_POINTS) - 1))
    return dict(char_vip_time=int(time.time()) + VIP_SECONDS if level else 0,
                char_vippoint=VIP_POINTS[level], char_super_vip_time=0)


def write_vip(head, state):
    """Ghi vào phần đầu cố định của gói CHAR_BASIC (S1016)."""
    values = vip_fields(state)
    for offset, key in ((6, 'char_vip_time'), (46, 'char_vippoint'), (68, 'char_super_vip_time')):
        struct.pack_into('<I', head, offset, values[key])
