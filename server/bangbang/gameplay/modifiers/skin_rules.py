"""One item per skin, its rank and its name.

The source tables hold some skins twice: two items, often of two ranks, that put on the same appearance.
`same_skin` names the item to keep for each of them; every bag and list then shows that one only.
The client has the same table in client/dist/bundles/skin_rules.js (tests/test_skin_rules.py compares them).
"""
from __future__ import annotations

import json

from bangbang.application.paths import GAMEPLAY_DATA_DIR

RANKS = {'A': 2, 'S': 3, 'SS': 4, 'SSS': 5}
_RULES = json.loads((GAMEPLAY_DATA_DIR / 'skin_rules.json').read_text(encoding='utf-8'))
SAME_SKIN = {int(item): keep for item, keep in _RULES['same_skin'].items()}
_CHANGES = {item: {} for item in {*_RULES['ranks'], *_RULES['names']}}
for _item, _rank in _RULES['ranks'].items():
    _CHANGES[_item]['iQuality'] = str(RANKS[_rank])
for _item, _name in _RULES['names'].items():
    _CHANGES[_item]['szName'] = _name


def item_rows(rows):
    """ItemTemplate rows with the ranks and names of this game."""
    return tuple(dict(row, **_CHANGES[row['nItemId']]) if row.get('nItemId') in _CHANGES else row for row in rows)


def one_item_per_skin(containers):
    """Change the bag in place: a second item of a skin becomes the kept one, or goes when that is owned too."""
    bag = containers.get('6')
    if not bag or not any(item['template_id'] in SAME_SKIN for item in bag):
        return containers
    owned = {item['template_id'] for item in bag if item['count'] > 0 and not item.get('life_time')}
    result = []
    for item in bag:
        keep = SAME_SKIN.get(item['template_id'])
        if keep is not None:
            if keep in owned:
                continue
            item = dict(item, template_id=keep)
            if item['count'] > 0 and not item.get('life_time'):
                owned.add(keep)
        result.append(item)
    containers['6'] = result
    return containers
