"""Thẻ tank: 100 thẻ đổi tank, 1 thẻ chơi thử 1 ngày, đã có tank thì bán 50 Xu khóa mỗi thẻ.

Thẻ là món "Mảnh <tank>" của dữ liệu gốc (mail_rewards.catalog, `card_tank`).
Tank chơi thử là một dòng gara có `exist_time` = lúc hết hạn (giây); tank sở hữu có `exist_time` = 0.
"""
from __future__ import annotations

from copy import deepcopy
import json
import time

from bangbang.persistence import storage
from bangbang.persistence.storage_import import garage_payload
from bangbang.services import cosmetic_shop_service, inventory_service, mail_rewards
from bangbang.services.mail_rewards import RewardError

NEED, SELL_PRICE, TRIAL_SECONDS = 100, 50, 86400


def _take(containers, item_id, count):
    bag = containers.get('3', [])
    left = count
    for item in [row for row in bag if row['template_id'] == item_id and not row.get('life_time') and not row['ext_flag'] & 2]:
        used = min(left, item['count'])
        item['count'] -= used
        left -= used
        if not item['count']:
            bag.remove(item)
        if not left:
            return
    raise RewardError('cards_short', f'Cần {count} thẻ, bạn chưa đủ.')


def use(db, state, op, item_id, now=None):
    """Caller owns the transaction. Returns (message, native packets)."""
    if any(state.get(key) for key in ('battle', 'started_room', 'tank_selection', 'room', 'multiplayer_room_id')):
        raise RewardError('card_phase', 'Về sảnh để dùng thẻ tank.')
    now = int(time.time()) if now is None else now
    available = mail_rewards.catalog(db)
    card = available.get('item:' + str(item_id)) or {}
    tank_id = card.get('card_tank')
    if not tank_id:
        raise RewardError('card_invalid', 'Đây không phải thẻ tank dùng được.')
    name = available['tank:' + str(tank_id)]['name']
    pid = storage.profile_id()
    saved = {row['uuid']: (row['ordinal'], json.loads(row['data'])) for row in db.execute(
        'SELECT uuid,ordinal,data FROM garage WHERE profile_id=? AND tank_id=?', (pid, tank_id))}
    owned = any(mail_rewards.owns(tank) for _, tank in saved.values())
    if op == 'sell':
        if not owned:
            raise RewardError('tank_needed', 'Chỉ bán được thẻ của tank bạn đã có.')
        count = sum(row['count'] for row in inventory_service.load(db).get('3', [])
                    if row['template_id'] == item_id and not row.get('life_time') and not row['ext_flag'] & 2)
        if not count:
            raise RewardError('cards_short', 'Bạn không có thẻ này.')
        value = mail_rewards.plan(db, pid, [dict(kind='currency', id='gift', quantity=count * SELL_PRICE)], available)
        message = f'Đã bán {count} thẻ {name}, nhận {count * SELL_PRICE} Xu khóa.'
    elif owned:
        raise RewardError('already_owned', f'Bạn đã có tank {name}. Hãy bán thẻ.')
    elif op == 'tank':
        count = NEED
        value = mail_rewards.plan(db, pid, [dict(kind='tank', id=tank_id, quantity=1)], available)
        message = f'Đã đổi 100 thẻ lấy tank {name}.'
    else:
        count = 1
        containers = inventory_service.load(db)
        ordinal, tank = next(iter(saved.values()), (None, None))
        if tank is None:
            ordinal = db.execute('SELECT COALESCE(MAX(ordinal),-1)+1 FROM garage WHERE profile_id=?', (pid,)).fetchone()[0]
            tank = mail_rewards.new_tank(db, tank_id)
        tank = dict(tank, exist_time=max(now, tank['exist_time']) + TRIAL_SECONDS)
        garage = [row for row in (json.loads(r['data']) for r in db.execute(
            'SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal', (pid,))) if row['uuid'] != tank['uuid']]
        value = dict(before=deepcopy(containers), containers=containers, wallet=cosmetic_shop_service.snapshot(db),
                     new_tanks=[(ordinal, tank)], garage=garage + [tank])
        message = f'Chơi thử tank {name} thêm 1 ngày.'
    _take(value['containers'], item_id, count)
    return message, mail_rewards.commit_plan(db, state, value)


def expire(db, state, now=None):
    """Remove the trial tanks that are over; returns the new garage packet when something changed."""
    now = int(time.time()) if now is None else now
    pid = storage.profile_id()
    over = [row['uuid'] for row in db.execute('SELECT uuid,data FROM garage WHERE profile_id=?', (pid,))
            if 0 < json.loads(row['data']).get('exist_time', 0) <= now]
    if not over or state.get('battle') or state.get('started_room') or state.get('tank_selection'):
        return []
    with db:
        db.executemany('DELETE FROM garage WHERE profile_id=? AND uuid=?', [(pid, uuid) for uuid in over])
    from bangbang.network.sixcube_server import garage_for_state
    return [(1150, garage_payload(garage_for_state(state), mail_rewards.GARAGE_SNAPSHOT_TRAILER))]
