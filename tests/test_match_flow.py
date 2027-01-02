"""Room seats, warmup, match channels and immutable countdown."""
import unittest
from test_asset_readiness import ROOM_CONFIG, _request, RoomHub


class MatchFlow(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.hub = RoomHub(clock=lambda: self.now, code_factory=lambda: 424242)
        self.gen = {i: self.hub.register(i, dict(name=str(i), tank_id=10000001+i), {}) for i in (1,2,3)}
        self.hub.create(1, self.gen[1], dict(ROOM_CONFIG, team_size=3))
        self.hub.join(2, self.gen[2], '424242', 2)
        self.hub.join(3, self.gen[3], '424242', 1)
        self.seq = 0

    def snap(self, i=1):
        return self.hub.snapshot(i, self.gen[i])

    def cmd(self, i, action, **data):
        self.seq += 1
        return self.hub.command(i, self.gen[i], _request('x'+str(self.seq), action, **data))

    def test_member_and_owner_choose_exact_vacant_slot(self):
        for i, slot in ((3,7),(1,6)):
            reply = self.cmd(i, 'team', camp=2, slot=slot, revision=self.snap()['room']['revision'])
            self.assertTrue(reply['ok'])
            self.assertEqual(reply['room']['seats'][slot]['account_id'], i)
        rev = self.snap()['room']['revision']
        for slot in [6,7,8]:
            self.assertFalse(self.cmd(2, 'team', camp=2, slot=slot, revision=rev)['ok'])
        self.assertFalse(self.cmd(2, 'kick', slot=7, expected_account_id=3, revision=rev)['ok'])
        self.assertTrue(self.cmd(1, 'kick', slot=7, expected_account_id=3, revision=rev)['ok'])
        self.assertIsNone(self.snap(3)['room'])

    def test_full_room_including_bots_does_not_replace_a_seat(self):
        for i, camp in enumerate((1, 2, 2)):
            req = _request(f'bot-{i}', 'add_bot', camp=camp, level=1, revision=self.snap()['room']['revision'])
            reply = self.hub.command(1, self.gen[1], req, bot=dict(tank_level=1, tank_id=10000004))
            self.assertTrue(reply['ok'])
        guest = self.hub.register(4, dict(name='Guest', tank_id=10000005), {})
        with self.assertRaises(ValueError):
            self.hub.join(4, guest, '424242')
        self.assertEqual(self.snap()['room']['bot_count'], 3)

    def start(self):
        for i in self.gen:
            self.cmd(i, 'asset_hello', protocol=1)
            self.cmd(i, 'ready', ready=True)
        self.hub.begin_selection(1, self.gen[1], seconds=30)
        self.hub.lock(1, self.gen[1])

    def test_waiting_room_preloads_the_map_and_only_the_own_tank(self):
        from bangbang.services import asset_manifest
        warm = {i: self.snap(i)['warmup'] for i in (1, 2)}
        for i, tank in ((1, 10000002), (2, 10000003)):
            self.assertEqual([a['tank'] for a in warm[i]['match']['actors']], [tank])
            self.assertTrue(warm[i]['groups']['map'])
        ids = asset_manifest.RESOLVER.warm_ids()
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(len(ids), 200)
        self.assertLess(sum(asset_manifest.RESOLVER._load()['assets'][i]['bytes'] for i in ids), 25_000_000)
        # Picking a tank stays private until it is locked.
        for i in self.gen:
            self.cmd(i, 'ready', ready=True)
        self.hub.begin_selection(1, self.gen[1], seconds=30)
        self.assertEqual(len(self.snap(2)['warmup']['match']['actors']), 1)

    def test_locked_loadout_preloads_without_ack_and_deadline_freezes(self):
        self.start()
        snap = self.snap(2)
        self.assertTrue(snap['warmup']['groups']['tank'])
        self.assertNotIn('assets', snap)
        self.assertFalse(self.hub.claim_selection_starts())
        self.now += 30
        self.assertRaises(ValueError, self.hub.lock, 2, self.gen[2])
        self.assertFalse(self.hub.claim_selection_starts())
        snap = self.snap()
        self.assertNotIn('warmup', snap)
        self.assertTrue(snap['assets']['config'])
        self.assertTrue(self.cmd(1, 'asset_progress', config=snap['assets']['config'], percent=42)['ok'])
        self.assertEqual(self.snap(2)['match']['progress'][1], 42)

    def test_team_chat_is_private_and_all_is_room_scoped(self):
        self.start()
        mid = self.snap()['match']['id']
        self.now += 30
        self.assertTrue(self.cmd(1, 'match_chat', match_id=mid, channel='team', text='go')['ok'])
        self.assertFalse(self.snap(2)['match']['messages'])
        self.assertEqual(self.snap(3)['match']['messages'][0]['text'], 'go')
        self.assertTrue(self.cmd(2, 'match_chat', match_id=mid, channel='all', text='hi')['ok'])
        self.assertEqual(len(self.snap(3)['match']['messages']), 2)
        self.assertFalse(self.cmd(3, 'match_chat', match_id='old', channel='all', text='no')['ok'])


class SelectionShop(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from bangbang.persistence import storage
        from bangbang.services import normal_shop_service as shop, inventory_service
        self.shop = shop
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        with storage.connection() as live:
            live.backup(self.db)
        # The admin's wallet never goes down, so buy with an ordinary character.
        from bangbang.services.admin_perks import admin_username
        row = self.db.execute('select min(profile_id) from characters where username is not ?',
                              (admin_username(self.db),)).fetchone()
        if row[0] is None:
            self.skipTest('no ordinary character in this database')
        player = row[0]
        self.enterContext(storage.for_profile(player))
        self.state = dict(char_id=player, tank_selection={'remaining': 5}, tank_id=10000044, room={'room_id': 42})
        containers = inventory_service.load(self.db)
        containers['6'] = []
        inventory_service.save(containers, self.db)
        wallet = shop.cosmetic_shop.snapshot(self.db)
        wallet['currency'][0], wallet['currency'][2] = 4200, 3000
        shop.cosmetic_shop._set(self.db, shop.cosmetic_shop.PROFILE, wallet)
        self.db.commit()
        self.ctx = shop.session()
        self.intent = dict(kind='buy', goods_id=next(o['goodsId'] for o in shop.public_catalog()['offers']
                           if o['itemId']==2904401), payment='primary', quantity=1)

    def buy(self, action='preview', **kwargs):
        import json
        body = self.shop.packet(dict(request_id='test', operation_id='match-purchase', action=action,
                                     intent=self.intent, **kwargs))[1]
        packets, _ = self.shop.apply(self.state, body, self.db, self.ctx)
        return json.loads(packets[-1][1][2:])

    def test_selection_purchase_requires_live_clock_and_matching_tank(self):
        self.state['tank_id'] = 10000001
        self.assertFalse(self.buy()['ok'])
        self.state['tank_id'] = 10000044
        before = self.shop._snapshot(self.db)['wallet']['currency'][0]
        preview = self.buy()
        self.assertTrue(preview['ok'], preview)
        self.assertEqual(self.shop._snapshot(self.db)['wallet']['currency'][0], before)
        self.state['tank_selection']['remaining'] = 0
        self.assertFalse(self.buy('apply', proof=preview['proof'])['ok'])
        self.state['tank_selection']['remaining'] = 3
        receipt = self.buy('apply', proof=preview['proof'])
        self.assertTrue(receipt['ok'], receipt)
        self.assertTrue(self.buy('apply', proof=preview['proof'])['duplicate'])
        after = self.shop._snapshot(self.db)
        self.assertEqual(after['wallet']['currency'][0], before-1250)
        self.assertEqual(after['wallet']['currency'][2], 500)
        self.assertEqual([item['template_id'] for item in after['containers']['6']], [2904401])


if __name__ == '__main__':
    unittest.main()
