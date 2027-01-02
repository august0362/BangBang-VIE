"""Every box in the bag can be opened once, for a normal account, and never lost without its reward.

    python -B -X utf8 tools/test_bag_boxes.py
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

from bangbang.gameplay.modes.entertainment import rewards as ent_rewards  # noqa: E402
from bangbang.persistence import storage  # noqa: E402
from bangbang.services import cosmetic_shop_service as shop  # noqa: E402
from bangbang.services import inventory_service as inventory  # noqa: E402
from bangbang.services import normal_shop_service as normal_shop  # noqa: E402
from bangbang.services import quest_service  # noqa: E402
from bangbang.services import shop_boxes  # noqa: E402

SMALL_EGG, BIG_EGG, TANK_EGG = 2004062, 2004063, 2009302
CARD = 2902005   # thẻ Gundam
CONTEXT = {'secret': b'x' * 32, 'generation': 'a' * 32}


class BagBoxTest(unittest.TestCase):
    pid = 777002

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='bb-bag-test-'))
        shutil.copy2(ROOT / 'data' / 'bangbang.sqlite3', self.tmp / 'bangbang.sqlite3')
        self.env = patch.dict('os.environ', {'BB_DATABASE': str(self.tmp / 'bangbang.sqlite3')})
        self.env.start()
        storage._resolved_database.cache_clear()
        self.state = dict(char_id=self.pid, name='bag_tester', level=1, exp=0, tank_id=10000019)
        with storage.connection(write=True) as db:
            db.execute('INSERT OR IGNORE INTO users VALUES(?,?,?,?)', ('bag_tester', 's', 'p', 1700000000))
            db.execute('INSERT OR REPLACE INTO worlds(profile_id,state,arena,updated_ms) VALUES(?,?,NULL,0)',
                       (self.pid, json.dumps(self.state)))
            db.execute('INSERT OR REPLACE INTO characters(profile_id,username) VALUES(?,?)', (self.pid, 'bag_tester'))
            self._set(db, shop.PROFILE, {'avatar': 0, 'decorate': 0, 'currency': [0, 5000, 2000, 0, 0, 0]})
            self._set(db, inventory.SETTING, {str(c): [] for c in (2, 3, 4, 5, 6, 7, 9, 10)})

    def tearDown(self):
        storage.close_cached_connections()
        self.env.stop()
        storage._resolved_database.cache_clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _set(self, db, name, value):
        db.execute('INSERT OR REPLACE INTO settings(name,value) VALUES(?,?)',
                   (storage.setting_key(name, self.pid), json.dumps(value)))

    def _bag(self):
        with storage.connection() as db, storage.for_profile(self.pid):
            return inventory.load(db)

    def _wallet(self):
        with storage.connection() as db, storage.for_profile(self.pid):
            return shop._get(db, shop.PROFILE)['currency']

    def _put(self, ident, count=1, slot=0, container='2', **extra):
        bag = self._bag()
        item = dict.fromkeys(inventory.FIELDS, 0)
        item.update(uuid=f'{ident}-{slot}', template_id=ident, count=count, slot_no=slot, **extra)
        bag[container].append(item)
        with storage.connection(write=True) as db:
            self._set(db, inventory.SETTING, bag)
        return dict(container=int(container), uuid=item['uuid'], template_id=ident, count=count, slot_no=slot)

    def _send(self, **request):
        raw = json.dumps(dict(v=1, request_id=uuid.uuid4().hex, **request)).encode()
        with storage.connection() as db, storage.for_profile(self.pid):
            packets, error = normal_shop.apply(self.state, struct.pack('<H', len(raw)) + raw, db, CONTEXT)
        body = next(b for m, b in packets if m == normal_shop.REPLY)
        return json.loads(body[2:]), packets, error

    def _open(self, ref, operation=None):
        operation = operation or uuid.uuid4().hex
        intent = dict(kind='open_box', item=ref)
        if not normal_shop.catalog()['boxes'][str(ref['template_id'])].get('card_item'):
            intent['card'] = CARD
        preview, _, error = self._send(action='preview', operation_id=operation, intent=intent)
        if error:
            return preview, [], operation, None
        request = dict(action='apply', operation_id=operation, intent=intent, proof=preview['proof'])
        reply, packets, _ = self._send(**request)
        return reply, packets, operation, (preview, request)

    def _count(self, ident):
        return sum(i['count'] for c in self._bag().values() for i in c if i['template_id'] == ident)

    def test_every_box_opens_and_the_receipt_is_what_the_account_gets(self):
        for ident, box in normal_shop.public_catalog()['boxes'].items():
            with self.subTest(box=box['name']):
                with storage.connection(write=True) as db:
                    self._set(db, inventory.SETTING, {str(c): [] for c in (2, 3, 4, 5, 6, 7, 9, 10)})
                ref, before = self._put(int(ident), 2), self._wallet()
                reply, packets, _, _ = self._open(ref)
                self.assertTrue(reply['ok'], reply)
                self.assertEqual(self._count(int(ident)), 1)
                rewards = reply['receipt']['rewards']
                self.assertTrue(rewards)
                self.assertIn(1100, [m for m, _ in packets])
                for reward in rewards:
                    if reward['kind'] == 'currency':
                        index = reward['id'] - 1
                        self.assertEqual(self._wallet()[index] - before[index], reward['quantity'])
                    elif reward['kind'] == 'item':
                        self.assertEqual(self._count(reward['id']), reward['quantity'])

    def test_both_prizes_of_the_happy_eggs(self):
        for egg, prize in ((SMALL_EGG, 188), (BIG_EGG, 1888)):
            with patch.object(shop_boxes.secrets, 'randbelow', side_effect=lambda n: 0):
                before = self._wallet()[2]
                reply, *_ = self._open(self._put(egg, slot=egg % 10))
            self.assertEqual(reply['receipt']['outcome'], 'main')
            self.assertEqual(self._wallet()[2] - before, prize)
            with patch.object(shop_boxes.secrets, 'randbelow', side_effect=lambda n: n - 1):
                reply, *_ = self._open(self._put(egg, slot=egg % 10))
            self.assertEqual(reply['receipt']['outcome'], 'material')
            with patch.object(shop_boxes.secrets, 'randbelow', side_effect=lambda n: n // 2):
                reply, *_ = self._open(self._put(egg, slot=egg % 10))
            self.assertEqual([(r['id'], r['quantity']) for r in reply['receipt']['rewards']], [(CARD, 5)])

    def test_double_open_gives_one_reward(self):
        ref = self._put(SMALL_EGG, 1)
        reply, _, operation, (preview, request) = self._open(ref)
        bag, wallet = self._bag(), self._wallet()
        again, _, _ = self._send(**request)                       # same click sent twice
        self.assertTrue(again['duplicate'])
        self.assertEqual(again['receipt'], reply['receipt'])
        other, _, error = self._send(**dict(request, operation_id=uuid.uuid4().hex))   # second tab, same preview
        self.assertFalse(other['ok'], error)
        self.assertFalse(self._open(ref)[0]['ok'])                # second tab, item already gone
        self.assertEqual((self._bag(), self._wallet()), (bag, wallet))

    def test_full_material_bag_keeps_the_egg(self):
        bag = self._bag()
        for slot in range(135):
            item = dict.fromkeys(inventory.FIELDS, 0)
            item.update(uuid=f'full-{slot}', template_id=3000264, count=9999, slot_no=slot)
            bag['3'].append(item)
        with storage.connection(write=True) as db:
            self._set(db, inventory.SETTING, bag)
        reply, *_ = self._open(self._put(SMALL_EGG))
        self.assertEqual(reply['error']['code'], 'bag_full')
        self.assertEqual(self._count(SMALL_EGG), 1)

    def test_odds(self):
        values = [dict(outcome=o) for o in ('main', 'card', 'material')]
        for owned, expected in ((False, {'main': 1, 'card': 89, 'material': 10}), (True, {'card': 90, 'material': 10})):
            found = {}
            for roll in range(100):
                with patch.object(shop_boxes.secrets, 'randbelow', return_value=roll):
                    outcome = shop_boxes.select(values[owned:])['outcome']
                found[outcome] = found.get(outcome, 0) + 1
            self.assertEqual(found, expected)

    def _own(self, tank, **extra):
        with storage.connection(write=True) as db:
            db.execute('INSERT INTO garage(profile_id,ordinal,uuid,tank_id,data) VALUES(?,?,?,?,?)',
                       (self.pid, 0, 'owned', tank, json.dumps(dict(self._tank(tank), **extra))))

    def test_egg_of_an_owned_tank_gives_cards_instead(self):
        self._own(10000052)
        with patch.object(shop_boxes.secrets, 'randbelow', side_effect=lambda n: 0):
            reply, *_ = self._open(self._put(TANK_EGG))
        self.assertEqual(reply['receipt']['outcome'], 'card')
        offer = next(o for o in normal_shop.catalog()['offers'] if o['itemId'] == TANK_EGG)
        buy, _, _ = self._send(action='preview', operation_id=uuid.uuid4().hex,
                               intent=dict(kind='buy', goods_id=offer['goodsId'], payment='primary', quantity=1))
        self.assertTrue(buy['ok'], buy)

    def _ask(self, **request):
        raw = json.dumps(dict(v=1, request_id=uuid.uuid4().hex, **request)).encode()
        with storage.connection() as db, storage.for_profile(self.pid):
            (reply,), extra = quest_service.handle_request(db, self.state, struct.pack('<H', len(raw)) + raw)
        return json.loads(reply[1][2:]), [m for m, _ in extra]

    def _card(self, op):
        return self._ask(action='tank_card', op=op, item_id=CARD)

    def _garage(self):
        with storage.for_profile(self.pid):
            return [t for t in storage.garage() if t['tank_id'] == 10000019]

    def test_cards_try_a_tank_then_buy_it_then_are_sold(self):
        self._put(CARD, 104, container='3')
        self.assertFalse(self._card('sell')[0]['ok'])                 # the tank is not owned yet
        reply, packets = self._card('trial')
        self.assertTrue(reply['ok'], reply)
        self.assertIn(1150, packets)
        trial = self._garage()[0]
        self.assertAlmostEqual(trial['exist_time'], time.time() + 86400, delta=5)
        self._card('trial')
        self.assertEqual(self._garage()[0]['exist_time'], trial['exist_time'] + 86400)
        self.assertTrue(self._card('tank')[0]['ok'])
        tanks = self._garage()
        self.assertEqual([(t['uuid'], t['exist_time']) for t in tanks], [(trial['uuid'], 0)])
        self.assertEqual(self._count(CARD), 2)
        self.assertFalse(self._card('trial')[0]['ok'])
        before = self._wallet()[2]
        self.assertTrue(self._card('sell')[0]['ok'])
        self.assertEqual((self._wallet()[2] - before, self._count(CARD)), (100, 0))
        self.assertFalse(self._card('sell')[0]['ok'])

    def test_too_few_cards_change_nothing(self):
        self._put(CARD, 99, container='3')
        self.assertFalse(self._card('tank')[0]['ok'])
        self.assertEqual((self._count(CARD), self._garage()), (99, []))
        self.assertFalse(self._ask(action='tank_card', op='tank', item_id=3000001)[0]['ok'])

    def test_a_trial_ends(self):
        self._own(10000019, exist_time=int(time.time()) - 1)
        self.assertEqual(self._garage(), [])
        _, packets = self._ask(action='list', category='daily')
        self.assertIn(1150, packets)
        with storage.connection() as db:
            self.assertFalse(db.execute('SELECT 1 FROM garage WHERE profile_id=?', (self.pid,)).fetchone())

    def test_achievement_points_buy_a_skin_once(self):
        with storage.connection(write=True) as db:
            quest_service.ensure_schema(db)
            db.execute('INSERT INTO achievement_progress_v1(profile_id,achievement_id,progress,target,completed_at,claimed_at,score_granted) '
                       'VALUES(?,?,1,1,1,1,?)', (self.pid, 1001, 600))
        offers = [o for o in normal_shop.catalog()['offers'] if o.get('points') == 500]
        reply, packets = self._ask(action='exchange_skin', item_id=offers[0]['itemId'])
        self.assertTrue(reply['ok'], reply)
        self.assertEqual((reply['summary']['achievement_score'], reply['summary']['ach_points']), (600, 100))
        self.assertEqual(self._count(offers[0]['itemId']), 1)
        self.assertEqual(self._ask(action='exchange_skin', item_id=offers[1]['itemId'])[0]['error']['code'], 'points_short')

    @staticmethod
    def _tank(ident):
        from bangbang.persistence.storage_import import GARAGE_FIELDS
        return dict({f: '' if t == 's' else 0 for f, t in GARAGE_FIELDS}, uuid='owned', tank_id=ident, level=1)

    def _happy(self, match, placement):
        state = dict(copy.deepcopy(self.state), room={'entertainment_mode': 'happy', 'map_id': 80})
        with storage.connection(write=True) as db:
            return ent_rewards.grant_match_rewards(
                db, state, types.SimpleNamespace(entertainment_mode='happy'),
                {'match_uuid': match, 'outcome': 'win' if placement == 1 else 'loss', 'placement': placement})

    def test_happy_match_gives_eggs_that_open_and_materials_in_their_own_tab(self):
        self._put(3000052, 7, slot=4)                              # bought or given elsewhere: stays
        bag = self._bag()
        bag['2'].append(dict(bag['2'][0], uuid='m15-777002-3000001', template_id=3000001, count=9, slot_no=5))
        with storage.connection(write=True) as db:
            self._set(db, inventory.SETTING, bag)
        self._happy('happy-1', 1)
        self._happy('happy-2', 2)
        bag = self._bag()
        self.assertEqual({i['template_id']: i['count'] for i in bag['2']}, {3000052: 7, BIG_EGG: 1, SMALL_EGG: 1})
        self.assertEqual({i['template_id']: i['count'] for i in bag['3']}, {3000001: 9 + 3 + 3, 3000052: 4})
        for egg in [i for i in bag['2'] if i['template_id'] in (BIG_EGG, SMALL_EGG)]:
            ref = {k: egg[k] for k in ('uuid', 'template_id', 'count', 'slot_no')}
            self.assertTrue(self._open(dict(ref, container=2))[0]['ok'])

    def test_full_bag_after_a_happy_match_is_reported_and_breaks_nothing(self):
        bag = self._bag()
        for slot in range(45):
            item = dict.fromkeys(inventory.FIELDS, 0)
            item.update(uuid=f'full-{slot}', template_id=2600002, count=1, slot_no=slot)
            bag['2'].append(item)
        with storage.connection(write=True) as db:
            self._set(db, inventory.SETTING, bag)
        reward = self._happy('happy-full', 1)
        self.assertEqual(reward['items_bag_full'], [{'item_id': BIG_EGG, 'count': 1}])
        self.assertEqual([i['item_id'] for i in reward['items']], [3000052, 3000001])
        self.assertEqual(len(self._bag()['2']), 45)
        self.assertLess(max(i['slot_no'] for i in self._bag()['2']), 45)


if __name__ == '__main__':
    unittest.main()
