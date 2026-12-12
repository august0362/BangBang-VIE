"""Native crystal ownership, boards and crafting; no live-battle writes."""
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
import json
from pathlib import Path
import random
import struct
import time
import uuid

from bangbang.persistence import storage, template_repo
from bangbang.services import inventory_service as inventory
from bangbang.services import cosmetic_shop_service as shop
from bangbang.persistence.storage_import import tank_instance_payload

SETTING = 'crystal_profile'
COMPETITIVE_SETTING = 'competitive_crystal_profile'
COMPETITIVE_CONFIG_PATH = Path(__file__).resolve().parent.parent / 'gameplay' / 'data' / 'competitive_crystals.json'
COMPETITIVE_MIGRATION_VERSION = 1
PIECES = 8000024
# Native CMT values; both packages spend COIN_GIFT, as approved.
PACKAGES = {5: (0, 1, 10), 6: (0, 5, 40), 3: (1, 1, 20), 4: (1, 5, 90)}
CAPACITY = {'3': 135, '10': 100}  # Native ITEM_SLOT_DIVIDE, zero-based.


@lru_cache(maxsize=8)
def _catalog(database):
    items = {int(r['nItemId']): r for r in template_repo.table_rows_merged('ItemTemplate_table.xml')}
    crystals = {i: r for i, r in items.items() if int(r.get('nType', 0)) == 56 and i % 10000 >= 100}
    if len(crystals) != 53:
        raise ValueError('Expected the approved 53 modern crystals')
    slots = {int(r['nPosId']): int(r['nCrystalType']) for r in storage.template_rows('CrystalSchemeTemplate_table.xml')}
    drops = defaultdict(list)
    for r in storage.template_rows('SecondDropTemplate_table.xml'):
        if r['nID'] not in ('301', '311', '321', '331'):
            continue
        group = int(r['nID'])
        ident, weight = int(r['nItemID']), int(r.get('iDropRate', 0))
        if weight <= 0:
            continue
        if ident not in crystals or int(r['iCountMin']) != 1 or int(r['iCountMax']) != 1:
            raise ValueError('Unexpected crystal drop')
        drops[group].append((ident, weight))
    if any(sum(w for _, w in drops[g]) != 10_000_000 for g in (301, 311, 321, 331)):
        raise ValueError('Crystal drop weights changed')
    attrs = defaultdict(list)
    for r in storage.template_rows('CrystalAttrTemplate_table.xml'):
        attrs[int(r['nAttrGroupId'])].append((int(r['nAttrType']), int(r['nValueType']), r['fAttrValue']))
    recipes = {int(r['nId']): r for r in storage.template_rows('ItemConvertTemplate_table.xml')
               if int(r.get('nType', 0)) == 29 and int(r['nNewItemId']) in crystals
               and int(crystals[int(r['nNewItemId'])]['iReuseD']) in (4, 5)}
    return items, crystals, slots, drops, attrs, recipes


def catalog():
    return _catalog(str(storage.database_path()))


template_repo.add_cache_listener(_catalog.cache_clear)


def initialize():
    catalog()
    competitive_catalog()
    with storage.connection(write=True) as db:
        if shop._get(db, SETTING) is None:
            shop._set(db, SETTING, {'boards': {str(i): {'name': '', 'items': [0] * 30} for i in (1, 2)},
                                    'rolls': [0, 0]})
        migrate_competitive_profile(db, commit=False)


def snapshot(db):
    profile = shop._get(db, SETTING)
    if profile is None:
        raise RuntimeError('Crystals have not been initialized')
    return profile


def pstr(text):
    raw = text.encode('utf-8')
    return struct.pack('<H', len(raw)) + raw


def board_packets(profile):
    boards = sorted(profile['boards'].items(), key=lambda pair: int(pair[0]))
    count = struct.pack('<H', len(boards))
    names = count + b''.join(struct.pack('<I', int(i)) + pstr(b['name']) for i, b in boards)
    details = count + b''.join(struct.pack('<31I', int(i), *b['items']) for i, b in boards)
    return [(1455, names), (1454, details)]


def limit_packet(profile):
    # Client adds one itself when describing the next guaranteed roll.
    return 1045, struct.pack('<HIiIi', 2, 284, profile['rolls'][0] % 5, 285, profile['rolls'][1] % 5)


def login_packets(db):
    profile = snapshot(db)
    return board_packets(profile) + [limit_packet(profile),
        (1100, inventory.list_payload(10, inventory.load(db).get('10', [])))]


def owned(containers):
    counts = Counter()
    for item in containers.get('10', []):
        counts[item['template_id']] += item['count']
    return counts


def validate_board(values, containers):
    _, crystals, slots, *_ = catalog()
    counts = Counter(i for i in values if i)
    for pos, ident in enumerate(values, 1):
        if ident and (ident not in crystals or int(crystals[ident]['iReuseA']) != slots[pos]):
            raise ValueError('Tinh thể không đúng loại ô.')
    if counts - owned(containers):
        raise ValueError('Không đủ tinh thể sở hữu để lưu bảng.')


def change_items(containers, ident, delta):
    template = catalog()[0][ident]
    container = str(template['nContType'])
    items = containers.setdefault(container, [])
    matches = [i for i in items if i['template_id'] == ident]
    if delta < 0:
        if sum(i['count'] for i in matches) < -delta:
            raise ValueError('Không đủ vật phẩm.')
        for item in matches:
            take = min(item['count'], -delta)
            item['count'] -= take
            delta += take
            if not item['count']:
                items.remove(item)
            if not delta:
                break
        return
    maximum = int(template['iStackMax'])
    for item in matches:
        take = min(maximum - item['count'], delta)
        item['count'] += take
        delta -= take
    occupied = {i['slot_no'] for i in items}
    while delta:
        slot = next((n for n in range(CAPACITY[container]) if n not in occupied), None)
        if slot is None:
            raise ValueError('Túi đã đầy.')
        take = min(maximum, delta)
        item = dict.fromkeys(inventory.FIELDS, 0)
        item.update(uuid='crystal-' + uuid.uuid4().hex, template_id=ident, count=take,
                    create_time=int(time.time()), slot_no=slot, ext_flag=1)
        items.append(item)
        occupied.add(slot)
        delta -= take


def bag_updates(before, after, containers):
    """Native delete/add events refresh open crystal windows as well as bags."""
    packets = []
    for container in sorted(containers):
        old = {i['uuid']: i for i in before.get(str(container), [])}
        new = {i['uuid']: i for i in after.get(str(container), [])}
        removed = [item for key, item in old.items() if key not in new]
        changed = [item for key, item in new.items() if old.get(key) != item]
        if removed:
            body = struct.pack('<IH', container, len(removed))
            body += b''.join(struct.pack('<h', i['slot_no']) for i in removed)
            body += struct.pack('<H', len(removed)) + b''.join(pstr(i['uuid']) for i in removed)
            packets.append((1103, body))
        if changed:
            packets.append((1100, inventory.list_payload(container, changed, notify_type=2)))
    return packets


def award_packet(ids, kind=19):
    # Craft animation draws one card per row and ignores m_count. Preserve each
    # roll, including duplicates, while exchange rewards may still be stacked.
    entries = [(ident, 1) for ident in ids] if kind == 19 else list(Counter(ids).items())
    # NotifySettleAward -> SettleAwardInfo -> one BATTLE_ST_BASE item vector.
    body = struct.pack('<I4iHIH', kind, 0, 0, 0, 0, 1, 0, len(entries))
    body += b''.join(struct.pack('<Ii', ident, count) for ident, count in entries)
    return 1104, body + struct.pack('<HiHBI', 0, 0, 0, 1, 0)


def craft(profile, containers, wallet, kind, rng):
    if kind not in PACKAGES:
        raise ValueError('Chỉ hỗ trợ hai gói chế tạo bằng xu khóa đã mở.')
    index, count, price = PACKAGES[kind]
    if wallet['currency'][2] < price:
        raise ValueError('Không đủ xu khóa.')
    drops = catalog()[3]
    ids = []
    for _ in range(count):
        profile['rolls'][index] += 1
        group = (301 if index == 0 else 321) + (10 if profile['rolls'][index] % 5 == 0 else 0)
        draw = rng.randrange(10_000_000)
        for ident, weight in drops[group]:
            if draw < weight:
                ids.append(ident)
                change_items(containers, ident, 1)
                break
            draw -= weight
        else:
            raise RuntimeError('Unreachable crystal draw')
    wallet['currency'][2] -= price
    return ids


def apply(state, mid, payload, db, *, rng=None):
    """Validate before committing wallet, items, counters and boards together."""
    try:
        if mid == 423:
            shop._end(payload, 0)
            return board_packets(snapshot(db)), None
        if mid == 560:
            kind, = struct.unpack_from('<I', payload)
            shop._end(payload, 4)
            if kind != 20:
                return [], None
            return [(1524, struct.pack('<IH', 20, 0))], None
        if state.get('battle'):
            raise ValueError('Hãy về sảnh hoặc phòng chọn tank để đổi tinh thể.')
        db.execute('BEGIN IMMEDIATE')
        profile, containers, wallet = snapshot(db), inventory.load(db), shop.snapshot(db)
        previous_items = deepcopy(containers)
        boards = profile['boards']
        packets, changed_containers = [], set()
        if mid == 424:
            values = struct.unpack_from('<31I', payload)
            shop._end(payload, 124)
            if str(values[0]) not in boards:
                raise ValueError('Bảng tinh thể chưa tồn tại.')
            validate_board(values[1:], containers)
            boards[str(values[0])]['items'] = list(values[1:])
            packets = board_packets(profile) + [(1456, struct.pack('<I', 0))]
        elif mid == 425:
            ident, size = struct.unpack_from('<IH', payload)
            name = payload[6:6 + size].decode('utf-8')
            shop._end(payload, 6 + size)
            if len(name) > 32 or any(ord(c) < 32 for c in name):
                raise ValueError('Tên bảng tinh thể không hợp lệ.')
            if str(ident) not in boards:
                if ident != len(boards) + 1 or ident > 255:
                    raise ValueError('Không thể thêm bảng tinh thể này.')
                boards[str(ident)] = {'name': name, 'items': [0] * 30}
            else:
                boards[str(ident)]['name'] = name
            packets = board_packets(profile) + [(1457, struct.pack('<I', 0))]
        elif mid == 427:
            ident, size = struct.unpack_from('<IH', payload)
            tank_uuid = payload[6:6 + size].decode('utf-8')
            shop._end(payload, 6 + size)
            if str(ident) not in boards:
                raise ValueError('Bảng tinh thể chưa tồn tại.')
            row = db.execute('SELECT data FROM garage WHERE profile_id=? AND uuid=?',
                             (storage.profile_id(), tank_uuid)).fetchone()
            if row is None:
                raise ValueError('Tank không thuộc sở hữu của bạn.')
            record = json.loads(row[0])
            if record.get('tank_id') in storage.DEFERRED_TANKS:
                raise ValueError('Tank này hiện chưa mở gán bảng tinh thể.')
            record['crystal_scheme_id'] = ident
            db.execute('UPDATE garage SET data=? WHERE profile_id=? AND uuid=?',
                       (json.dumps(record, ensure_ascii=False), storage.profile_id(), tank_uuid))
            selected = (state.get('selected_tank_uuid') == tank_uuid or
                        not state.get('selected_tank_uuid') and state.get('tank_id') == record['tank_id'])
            visible = dict(record, ext_flag=(record['ext_flag'] & ~2) | (2 if selected else 0))
            packets = [(1151, tank_instance_payload(visible) + b'\x13')]
        elif mid == 430:
            kind, = struct.unpack_from('<I', payload)
            shop._end(payload, 4)
            ids = craft(profile, containers, wallet, kind, rng or random.SystemRandom())
            changed_containers.add(10)
            packets = [limit_packet(profile), award_packet(ids)]
            packets.insert(0, (1039, struct.pack('<HH6i', 2, 0, *wallet['currency'])))
        elif mid == 426:
            kind, count = struct.unpack_from('<IH', payload)
            if kind != 1 or not 0 < count <= 1000:
                raise ValueError('Yêu cầu bán tinh thể không hợp lệ.')
            ids = struct.unpack_from('<' + 'I' * count, payload, 6)
            shop._end(payload, 6 + 4 * count)
            reserved = Counter()
            for board in boards.values():
                reserved |= Counter(i for i in board['items'] if i)
            selling = Counter(ids)
            if selling - (owned(containers) - reserved) or any(i not in catalog()[1] for i in selling):
                raise ValueError('Tinh thể đang dùng trong bảng hoặc không đủ để bán.')
            pieces = 0
            for ident, amount in selling.items():
                change_items(containers, ident, -amount)
                pieces += 10 * int(catalog()[1][ident]['iReuseD']) * amount
            change_items(containers, PIECES, pieces)
            changed_containers.update((3, 10))
            packets = [(1459, struct.pack('<I', 0))]
        elif mid == 155:
            count, = struct.unpack_from('<H', payload)
            if not 0 < count <= 100:
                raise ValueError('Yêu cầu đổi tinh thể không hợp lệ.')
            requests = [struct.unpack_from('<II', payload, 2 + 8 * i) for i in range(count)]
            offset = 2 + 8 * count
            coins, = struct.unpack_from('<H', payload, offset)
            shop._end(payload, offset + 2)
            if coins:
                raise ValueError('Đổi tinh thể chỉ dùng mảnh tinh thể.')
            ids = []
            for ident, amount in requests:
                recipe = catalog()[5].get(ident)
                if recipe is None or not 0 < amount <= 999:
                    raise ValueError('Công thức đổi chưa được mở.')
                out = int(recipe['nNewItemId'])
                change_items(containers, PIECES, -int(recipe['iCount1']) * amount)
                change_items(containers, out, amount)
                ids.extend([out] * amount)
            packets = [award_packet(ids, 8)]
            changed_containers.update((3, 10))
        else:
            raise ValueError('Thao tác tinh thể chưa hỗ trợ.')
        shop._set(db, SETTING, profile)
        shop._set(db, shop.PROFILE, wallet)
        inventory.save(containers, db)
        packets = bag_updates(previous_items, containers, changed_containers) + packets
        db.commit()
        return packets, None
    except (ValueError, UnicodeError, struct.error) as exc:
        db.rollback()
        message = str(exc) if type(exc) is ValueError else 'Yêu cầu tinh thể không hợp lệ.'
        packets = [shop.tip(mid, message)]
        if mid in (424, 425):
            packets += board_packets(snapshot(db)) + [(1456 if mid == 424 else 1457, struct.pack('<I', 1))]
        return packets, message
    except BaseException:
        db.rollback()
        raise


@lru_cache(maxsize=4)
def _load_competitive_config(config_path):
    raw = json.loads(Path(config_path).read_text(encoding='utf-8'))
    types = {}
    by_attr = {}
    by_native_lv5 = {}
    legacy_to_type = {}
    for entry in raw['types']:
        cid = entry['id']
        types[cid] = entry
        by_attr[int(entry['attr_type'])] = entry
        by_native_lv5[int(entry['native_lv5_item_id'])] = entry
        for legacy_id in entry.get('legacy_item_ids', ()):
            legacy_to_type[int(legacy_id)] = cid
    if len(types) != 14:
        raise ValueError('Expected exactly 14 competitive crystal types')
    level_scaling = {int(k): Decimal(str(v)) for k, v in raw['progression']['level_scaling'].items()}
    legacy_level_map = {int(k): int(v) for k, v in raw['legacy_migration']['level_map'].items()}
    return {
        'config': raw,
        'types': types,
        'by_attr': by_attr,
        'by_native_lv5': by_native_lv5,
        'legacy_to_type': legacy_to_type,
        'level_scaling': level_scaling,
        'legacy_level_map': legacy_level_map,
        'max_level': int(raw['progression']['max_level']),
        'min_level': int(raw['progression']['min_level']),
        'upgrade_costs': raw['progression']['upgrade_costs'],
        'global_caps': raw['global_caps'],
    }


def competitive_catalog():
    """Return the validated provisional competitive crystal catalog (30 slots, 14 types, Lv1-3)."""
    return _load_competitive_config(str(COMPETITIVE_CONFIG_PATH))


def _format_decimal(value):
    normalized = format(value.normalize(), 'f')
    if '.' in normalized:
        normalized = normalized.rstrip('0').rstrip('.')
    return normalized or '0'


def competitive_attr_value(crystal_id, level):
    """Compute [attr_type, value_type, scaled_value_str] for a competitive crystal at Lv1..3."""
    cat = competitive_catalog()
    entry = cat['types'].get(crystal_id)
    if entry is None:
        raise ValueError(f'Tinh thể thi đấu không hợp lệ: {crystal_id}')
    lv = int(level)
    if lv not in cat['level_scaling']:
        raise ValueError(f'Cấp tinh thể thi đấu phải từ {cat["min_level"]} đến {cat["max_level"]}.')
    scaled = Decimal(str(entry['base_lv3_value'])) * cat['level_scaling'][lv]
    return [int(entry['attr_type']), int(entry['value_type']), _format_decimal(scaled)]


def map_legacy_item_to_competitive(item_id):
    """Map a legacy 5-level native crystal item ID to (competitive_id, competitive_level) or None."""
    if not item_id:
        return None
    cat = competitive_catalog()
    cid = cat['legacy_to_type'].get(int(item_id))
    if cid is None:
        return None
    _, crystals, *_ = catalog()
    row = crystals.get(int(item_id))
    legacy_lv = int(row['iReuseD']) if row is not None else 1
    comp_lv = cat['legacy_level_map'].get(legacy_lv, cat['min_level'])
    return cid, max(cat['min_level'], min(cat['max_level'], comp_lv))


def migrate_competitive_profile(db, *, commit=False):
    """Safely and idempotently initialize/map competitive crystal state from existing PvE data.

    - NEVER deletes, overwrites, or corrupts existing PvE `crystal_profile` or container 10 items.
    - All 14 competitive types are unlocked immediately at >= Lv1.
    - Legacy owned/equipped Lv1-5 crystals are mapped cleanly to Lv1-3 (Lv1-2 -> Lv1, Lv3-4 -> Lv2,
      Lv5 -> Lv3; legacy combined armor attr 2 -> blue_phys_armor).
    - Existing PvE boards are mirrored into competitive boards without modifying PvE boards.
    """
    existing = shop._get(db, COMPETITIVE_SETTING)
    if isinstance(existing, dict) and existing.get('migration_version', 0) >= COMPETITIVE_MIGRATION_VERSION:
        return existing

    cat = competitive_catalog()
    _, _, slots_map, *_ = catalog()
    levels = {cid: cat['min_level'] for cid in cat['types']}

    # Read-only inspection of legacy PvE inventory (container 10) and boards.
    try:
        containers = inventory.load(db)
    except Exception:
        containers = {}
    for item_id, count in owned(containers).items():
        if count <= 0:
            continue
        mapped = map_legacy_item_to_competitive(item_id)
        if mapped is not None:
            cid, comp_lv = mapped
            if comp_lv > levels[cid]:
                levels[cid] = comp_lv

    pve_profile = shop._get(db, SETTING)
    pve_boards = pve_profile.get('boards', {}) if isinstance(pve_profile, dict) else {}
    comp_boards = {}
    if pve_boards:
        for board_id, board in pve_boards.items():
            mapped_slots = [None] * 30
            raw_items = board.get('items', []) if isinstance(board, dict) else []
            for pos in range(1, 31):
                legacy_id = raw_items[pos - 1] if pos - 1 < len(raw_items) else 0
                mapped = map_legacy_item_to_competitive(legacy_id)
                if mapped is not None:
                    cid, comp_lv = mapped
                    if comp_lv > levels[cid]:
                        levels[cid] = comp_lv
                    if int(cat['types'][cid]['color']) == slots_map[pos]:
                        mapped_slots[pos - 1] = cid
            comp_boards[str(board_id)] = {
                'name': board.get('name', '') if isinstance(board, dict) else '',
                'slots': mapped_slots,
            }
    else:
        for i in (1, 2):
            comp_boards[str(i)] = {'name': '', 'slots': [None] * 30}

    profile = {
        'migration_version': COMPETITIVE_MIGRATION_VERSION,
        'migrated_at': int(time.time()),
        'source_pve_preserved': True,
        'levels': levels,
        'boards': comp_boards,
        'tank_boards': {},
    }
    shop._set(db, COMPETITIVE_SETTING, profile)
    if commit:
        db.commit()
    return profile


def competitive_snapshot(db):
    """Return the competitive crystal profile, safely migrating from PvE data on first access."""
    existing = shop._get(db, COMPETITIVE_SETTING)
    if isinstance(existing, dict) and existing.get('migration_version', 0) >= COMPETITIVE_MIGRATION_VERSION:
        return existing
    return migrate_competitive_profile(db, commit=True)


def validate_competitive_board(slots_list, profile=None):
    """Validate a 30-slot competitive board (all 30 slots unlocked, 14 types accessible)."""
    if not isinstance(slots_list, (list, tuple)) or len(slots_list) != 30:
        raise ValueError('Bảng tinh thể thi đấu phải có đúng 30 ô.')
    cat = competitive_catalog()
    _, _, slots_map, *_ = catalog()
    normalized = []
    for pos, entry in enumerate(slots_list, 1):
        if entry in (None, '', 0):
            normalized.append(None)
            continue
        if isinstance(entry, int):
            mapped = map_legacy_item_to_competitive(entry)
            if mapped is None:
                raise ValueError('Tinh thể không thuộc danh mục thi đấu.')
            cid = mapped[0]
        else:
            cid = str(entry)
        meta = cat['types'].get(cid)
        if meta is None:
            raise ValueError('Tinh thể không thuộc 14 loại tinh thể thi đấu.')
        if int(meta['color']) != slots_map[pos]:
            raise ValueError('Tinh thể không đúng màu ô.')
        if profile is not None:
            lv = int(profile.get('levels', {}).get(cid, 0))
            if not (cat['min_level'] <= lv <= cat['max_level']):
                raise ValueError('Tinh thể chưa hợp lệ trong hồ sơ thi đấu.')
        normalized.append(cid)
    return normalized


def save_competitive_board(db, board_id, slots_list, *, state=None, name=None):
    """Free loadout editing outside battle; frozen once a match starts."""
    if state and state.get('battle'):
        raise ValueError('Không thể thay đổi bảng tinh thể khi đang trong trận đấu.')
    db.execute('BEGIN IMMEDIATE')
    try:
        profile = deepcopy(migrate_competitive_profile(db, commit=False))
        normalized = validate_competitive_board(slots_list, profile)
        key = str(int(board_id))
        if key not in profile['boards']:
            if int(key) < 1 or int(key) > 255:
                raise ValueError('Mã bảng tinh thể không hợp lệ.')
            profile['boards'][key] = {'name': '', 'slots': normalized}
        else:
            profile['boards'][key]['slots'] = normalized
        if name is not None:
            if len(name) > 32 or any(ord(c) < 32 for c in name):
                raise ValueError('Tên bảng tinh thể không hợp lệ.')
            profile['boards'][key]['name'] = name
        shop._set(db, COMPETITIVE_SETTING, profile)
        db.commit()
        return profile
    except BaseException:
        db.rollback()
        raise


def assign_competitive_board(db, board_id, tank_uuid, *, state=None):
    """Assign a competitive board to an owned tank outside battle."""
    if state and state.get('battle'):
        raise ValueError('Không thể đổi bảng tinh thể khi đang trong trận đấu.')
    db.execute('BEGIN IMMEDIATE')
    try:
        profile = deepcopy(migrate_competitive_profile(db, commit=False))
        key = str(int(board_id))
        if key not in profile['boards']:
            raise ValueError('Bảng tinh thể thi đấu chưa tồn tại.')
        row = db.execute('SELECT data FROM garage WHERE profile_id=? AND uuid=?',
                         (storage.profile_id(), tank_uuid)).fetchone()
        if row is None:
            raise ValueError('Tank không thuộc sở hữu của bạn.')
        profile.setdefault('tank_boards', {})[tank_uuid] = int(key)
        shop._set(db, COMPETITIVE_SETTING, profile)
        db.commit()
        return profile
    except BaseException:
        db.rollback()
        raise


def upgrade_competitive_crystal(db, crystal_id, *, state=None):
    """Deterministic Lv1 -> Lv2 -> Lv3 upgrade (0% failure, no gacha, provisional pricing)."""
    if state and state.get('battle'):
        raise ValueError('Không thể nâng cấp tinh thể khi đang trong trận đấu.')
    cat = competitive_catalog()
    if crystal_id not in cat['types']:
        raise ValueError('Loại tinh thể thi đấu không hợp lệ.')
    db.execute('BEGIN IMMEDIATE')
    try:
        profile = deepcopy(migrate_competitive_profile(db, commit=False))
        wallet = shop.snapshot(db)
        current_level = int(profile['levels'].get(crystal_id, cat['min_level']))
        if current_level >= cat['max_level']:
            raise ValueError('Tinh thể đã đạt cấp tối đa (Lv3).')
        next_level = current_level + 1
        cost_key = f'{current_level}_to_{next_level}'
        cost_spec = cat['upgrade_costs'].get(cost_key)
        if cost_spec is None:
            raise ValueError('Chưa cấu hình chi phí nâng cấp cho cấp này.')
        currency_index = int(cost_spec['currency_index'])
        amount = int(cost_spec['amount'])
        if wallet['currency'][currency_index] < amount:
            raise ValueError('Không đủ tài nguyên để nâng cấp tinh thể.')
        wallet['currency'][currency_index] -= amount
        profile['levels'][crystal_id] = next_level
        shop._set(db, COMPETITIVE_SETTING, profile)
        shop._set(db, shop.PROFILE, wallet)
        db.commit()
        return {
            'crystal_id': crystal_id,
            'old_level': current_level,
            'new_level': next_level,
            'cost': dict(cost_spec),
            'profile': profile,
            'packets': [(1039, struct.pack('<HH6i', 2, 0, *wallet['currency']))],
        }
    except BaseException:
        db.rollback()
        raise


def competitive_build_from_legacy_board(items, *, level=None, max_level=None):
    """Convert a 30-slot native crystal item board (e.g. bot loadout) into competitive Lv1-3 attrs."""
    cat = competitive_catalog()
    cap = cat['max_level'] if max_level is None else min(cat['max_level'], int(max_level))
    result = []
    for item_id in list(items or ())[:30]:
        if not item_id:
            continue
        mapped = map_legacy_item_to_competitive(item_id)
        if mapped is None:
            continue
        cid, mapped_lv = mapped
        lv = max(cat['min_level'], min(cap, int(level) if level is not None else mapped_lv))
        result.append(competitive_attr_value(cid, lv))
    return result


def competitive_battle_build(db, tank_uuid=None, *, board_id=None):
    """Snapshot frozen competitive crystal build once at battle entry (never reads SQLite in ticks)."""
    profile = competitive_snapshot(db)
    ident = board_id
    if ident is None and tank_uuid:
        ident = profile.get('tank_boards', {}).get(tank_uuid)
        if ident is None:
            row = db.execute('SELECT data FROM garage WHERE profile_id=? AND uuid=?',
                             (storage.profile_id(), tank_uuid)).fetchone()
            if row is not None:
                ident = json.loads(row[0]).get('crystal_scheme_id') or 1
    ident = ident or 1
    board = profile.get('boards', {}).get(str(ident)) or next(iter(profile.get('boards', {}).values()), None)
    if not board:
        return []
    slots_list = validate_competitive_board(board['slots'], profile)
    levels = profile.get('levels', {})
    cat = competitive_catalog()
    return [
        competitive_attr_value(cid, max(cat['min_level'], min(cat['max_level'], int(levels.get(cid, cat['min_level'])))))
        for cid in slots_list if cid
    ]


def battle_build(db, tank_uuid, *, competitive=False, ruleset=None):
    """Snapshot once at battle entry, never read SQLite in combat ticks."""
    use_competitive = bool(competitive)
    if not use_competitive and ruleset is not None:
        if isinstance(ruleset, dict):
            use_competitive = bool(ruleset.get('competitive_crystals', ruleset.get('competitive', False)))
        elif isinstance(ruleset, str):
            use_competitive = ruleset == 'pvp_competitive'
        else:
            use_competitive = bool(getattr(ruleset, 'competitive_crystals', getattr(ruleset, 'competitive', False)))
    if use_competitive:
        return competitive_battle_build(db, tank_uuid)
    row = db.execute('SELECT data FROM garage WHERE profile_id=? AND uuid=?',
                     (storage.profile_id(), tank_uuid)).fetchone()
    if row is None:
        return []
    ident = json.loads(row[0]).get('crystal_scheme_id') or 1
    board = snapshot(db)['boards'].get(str(ident))
    if not board:
        return []
    validate_board(board['items'], inventory.load(db))
    _, crystals, _, _, attrs, _ = catalog()
    return [list(attr) for i in board['items'] if i for attr in attrs[int(crystals[i]['iReuseC'])]]
