"""Ghi lại mọi skin đang bán trong shop, theo hạng và bảng giá.

Skin SSS và SS chỉ bán mã nằm trong `for_sale` của server/bangbang/gameplay/data/skin_rules.json.
Skin S và A của mọi tank đang mở thì bán hết. Giá theo hạng ở SKIN_PRICES (normal_shop_service.py).

    python -B -X utf8 tools/shop_skins.py           ghi lại danh mục
    python -B -X utf8 tools/shop_skins.py --check   chỉ báo danh mục còn đúng hay không
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

from PIL import Image  # noqa: E402
from bangbang.gameplay.modifiers import skin_catalog_overrides, skin_rules  # noqa: E402
from bangbang.persistence.roster_policy import is_retired_tank  # noqa: E402
from bangbang.services import mail_rewards, normal_shop_service as shop  # noqa: E402

SKIN_TAB = 7
CARDS_PER_EGG = 5
REWARD_FIELDS = ('key', 'kind', 'id', 'category', 'name', 'max_quantity', 'unique', 'level', 'container', 'stack_max')


def asset_file(url):
    return ROOT / 'assets' / url.split('?')[0].lstrip('/')


def icon(url):
    """The small picture of an offer. The shop draws the tank itself and shows this only when it cannot."""
    path = asset_file(url)
    with Image.open(path) as image:
        width, height = image.size
    return dict(url=url.split('?')[0], width=width, height=height, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def egg_text(offer, boxes, rewards):
    box = boxes[str(offer['itemId'])]
    main = ' hoặc '.join(rewards[f"{row['kind']}:{row['id']}"]['name'] for row in box['main_rewards'])
    card = rewards[f"item:{box['card_item']}"]['name'] if box['card_item'] else 'thẻ của tank bạn chọn'
    return f'1% nhận {main}; 89% nhận {CARDS_PER_EGG} {card}; 10% nhận nguyên liệu. Gom 100 thẻ đổi được tank.'


def build(catalog, db):
    rules = json.loads((ROOT / 'server/bangbang/gameplay/data/skin_rules.json').read_text(encoding='utf-8'))
    names = {value: key for key, value in skin_rules.RANKS.items()}
    available = mail_rewards.catalog(db)
    rows = skin_catalog_overrides.effective_items(
        db, {int(row['nItemId']): row for row in mail_rewards.rows(db, 'ItemTemplate_table.xml')})
    tanks = {row['id']: row['name'] for row in available.values() if row['kind'] == 'tank'}
    before = {offer['itemId']: offer for offer in catalog['offers'] if offer['grantKind'] == 'skin'}
    picked, skins = list(rules['for_sale']), []
    for row in available.values():
        if row['category'] != 'skin':
            continue
        item = rows[row['id']]
        rank, tank = names.get(int(item['iQuality'])), int(item['iReuseA'])
        if is_retired_tank(tank) or tank not in tanks or not (row['id'] in picked or rank in ('S', 'A')):
            continue
        skins.append((rank, tank, row))
    missing = set(picked) - {row['id'] for _, _, row in skins}
    if missing:
        raise SystemExit(f'DỪNG: skin không bán được hoặc là bản trùng: {sorted(missing)}')
    order = {rank: index for index, rank in enumerate(('SSS', 'SS', 'S', 'A'))}
    skins.sort(key=lambda s: (order[s[0]], picked.index(s[2]['id']) if s[2]['id'] in picked else len(picked), s[2]['id']))
    offers = []
    for rank, tank, row in skins:
        old = before.get(row['id'])
        url = row.get('icon_url') or ''
        if old is None and not (url and asset_file(url).is_file()):
            raise SystemExit(f"DỪNG: skin {row['id']} {row['name']} chưa có ảnh nhỏ: {url}")
        offers.append(dict(
            goodsId=900_000_000 + row['id'], itemId=row['id'], tab=SKIN_TAB, grantKind='skin', name=row['name'],
            description=f'Skin hạng {rank} của {tanks[tank]}. Chỉ đổi hình dáng, không tăng chỉ số.',
            icon=old['icon'] if old else icon(url), containerType=6, maxCount=1, payments=shop.skin_payments(rank),
            canUseGift=False, autoUse=False, available=True,
            points=shop.SKIN_POINTS[rank]))
    first = next(index for index, offer in enumerate(catalog['offers']) if offer['grantKind'] == 'skin')
    others = [offer for offer in catalog['offers'] if offer['grantKind'] != 'skin']
    at = sum(offer['grantKind'] != 'skin' for offer in catalog['offers'][:first])
    rewards = {key: value for key, value in catalog['rewards'].items() if value.get('category') != 'skin' and not value.get('card_tank')}
    for _, _, row in skins:
        rewards[row['key']] = {field: row[field] for field in REWARD_FIELDS}
    cards = {row['card_tank']: row for row in available.values() if row.get('card_tank')}
    for row in cards.values():
        rewards[row['key']] = {field: row[field] for field in (*REWARD_FIELDS, 'card_tank')}
    boxes = {}
    for key, box in catalog['boxes'].items():
        if box['mode'] == 'random':
            tank = next((row['id'] for row in box['main_rewards'] if row['kind'] == 'tank'), None)
            box = dict(box, main_percent=1, card_percent=89, material_percent=10, card_quantity=CARDS_PER_EGG,
                       card_item=cards[tank]['id'] if tank else None, duplicate_policy='cards_when_owned')
        boxes[key] = box
    offers = [dict(offer, description=egg_text(offer, boxes, rewards)) if boxes.get(str(offer['itemId']), {}).get('mode') == 'random'
              else offer for offer in others[:at] + offers + others[at:]]
    result = dict(catalog, offers=offers, rewards=rewards, boxes=boxes)
    result['revision'] = shop.digest({key: value for key, value in result.items() if key != 'revision'})
    return result


def main():
    text = shop.CATALOG_PATH.read_text(encoding='utf-8')
    db = sqlite3.connect((ROOT / 'data/bangbang.sqlite3').as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        result = build(json.loads(text), db)
    finally:
        db.close()
    new = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    skins = [offer for offer in result['offers'] if offer['grantKind'] == 'skin']
    if new == text:
        print(f'SHOP ĐÚNG: {len(skins)} skin')
    elif '--check' in sys.argv:
        sys.exit('DỪNG: danh mục shop khác bảng hạng và giá. Chạy tools/shop_skins.py.')
    else:
        shop.CATALOG_PATH.write_text(new, encoding='utf-8', newline='\n')
        print(f'SHOP XONG: {len(skins)} skin')


if __name__ == '__main__':
    main()
