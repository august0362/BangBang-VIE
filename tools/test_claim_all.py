"""Nhận tất cả: every finished mission or achievement in one request and one transaction.

    python -B -X utf8 tools/test_claim_all.py
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

from bangbang.persistence import storage  # noqa: E402
from bangbang.services import cosmetic_shop_service as shop  # noqa: E402
from bangbang.services import inventory_service as inventory  # noqa: E402
from bangbang.services import quest_service, quest_templates  # noqa: E402

NOW = 1798800000  # 2027-01-01, Vietnam time


class ClaimAllTest(unittest.TestCase):
    pid = 777003

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='bb-claim-test-'))
        shutil.copy2(ROOT / 'data' / 'bangbang.sqlite3', self.tmp / 'bangbang.sqlite3')
        self.env = patch.dict('os.environ', {'BB_DATABASE': str(self.tmp / 'bangbang.sqlite3')})
        self.env.start()
        storage._resolved_database.cache_clear()
        self.state = dict(char_id=self.pid, name='claim_tester', level=1, exp=0, tank_id=10000019)
        with storage.connection(write=True) as db:
            db.execute('INSERT OR IGNORE INTO users VALUES(?,?,?,?)', ('claim_tester', 's', 'p', 1700000000))
            db.execute('INSERT OR REPLACE INTO worlds(profile_id,state,arena,updated_ms) VALUES(?,?,NULL,0)',
                       (self.pid, json.dumps(self.state)))
            db.execute('INSERT OR REPLACE INTO characters(profile_id,username) VALUES(?,?)', (self.pid, 'claim_tester'))
            self._set(db, shop.PROFILE, {'avatar': 0, 'decorate': 0, 'currency': [0, 5000, 2000, 0, 0, 0]})
            self._set(db, inventory.SETTING, {str(c): [] for c in (2, 3, 4, 5, 6, 7, 9, 10)})
            quest_service.ensure_schema(db)
            self.cat = quest_templates.load_catalog(db)

    def tearDown(self):
        storage.close_cached_connections()
        self.env.stop()
        storage._resolved_database.cache_clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _set(self, db, name, value):
        db.execute('INSERT OR REPLACE INTO settings(name,value) VALUES(?,?)',
                   (storage.setting_key(name, self.pid), json.dumps(value)))

    def _account(self):
        with storage.connection() as db, storage.for_profile(self.pid):
            world = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (self.pid,)).fetchone()[0])
            bag = {}
            for items in inventory.load(db).values():
                for item in items:
                    bag[item['template_id']] = bag.get(item['template_id'], 0) + item['count']
            return shop._get(db, shop.PROFILE)['currency'], bag, (world['level'], world['exp'])

    def _send(self, state=None, **request):
        raw = json.dumps(dict(v=1, request_id='request-1', **request)).encode()
        with storage.connection() as db, storage.for_profile(self.pid):
            reply, packets = quest_service.handle_request(db, state or self.state, struct.pack('<H', len(raw)) + raw, now=NOW)
        return json.loads(reply[0][1][2:]), packets

    def _finish(self, *quests, achievements=()):
        """Mark as finished; the real progress rules only ever raise a finished entry."""
        day = quest_templates.today_key(NOW)
        with storage.connection(write=True) as db:
            for ident in quests:
                db.execute("INSERT INTO quest_progress_v1(profile_id,quest_id,cycle_key,state,progress,target,updated_at,"
                           "completed_at) VALUES(?,?,?,'completed',999999,1,?,?)",
                           (self.pid, ident, quest_service._cycle_key(self.cat.quests[ident], day), NOW, NOW))
            for ident in achievements:
                db.execute('INSERT INTO achievement_progress_v1(profile_id,achievement_id,progress,target,completed_at) '
                           'VALUES(?,?,999999,1,?)', (self.pid, ident, NOW))

    def _pick(self, kind, count, category=None):
        found = [i for i, q in sorted(self.cat.quests.items())
                 if q.is_active_at(NOW) and q.pre_quest_id is None and (category is None or q.category == category)
                 and any(r.kind == kind for r in q.rewards)]
        self.assertGreaterEqual(len(found), count, kind)
        return found[:count]

    def _check_paid(self, before, reply):
        wallet, bag, _ = self._account()
        paid = {(r['kind'], str(r['id'])): r['qty'] for r in reply['rewards']}
        self.assertEqual(len(paid), len(reply['rewards']), 'each item is listed once')
        for index, coin in enumerate(('cash', 'golden', 'gift')):
            self.assertEqual(wallet[index] - before[0][index], paid.get(('currency', coin), 0), coin)
        items = {i: n - before[1].get(i, 0) for i, n in bag.items() if n != before[1].get(i, 0)}
        self.assertEqual(items, {int(i): n for (kind, i), n in paid.items() if kind == 'item'})

    def test_every_mission_tab_in_one_request_and_the_summary_is_what_was_paid(self):
        quests = {*self._pick('item', 4), *self._pick('fizz', 3, 'daily'), *self._pick('currency', 3, 'main')}
        self._finish(*quests, achievements=sorted(self.cat.achievements)[:2])
        before = self._account()
        reply, packets = self._send(action='claim_all', scope='quests')
        self.assertTrue(reply['ok'], reply)
        self.assertGreaterEqual(reply['claimed_count'], len(quests))
        self.assertEqual(reply['failed'], [])
        self._check_paid(before, reply)
        self.assertEqual([m for m, _ in packets].count(1039), 1)
        level, exp = self._account()[2]  # the bar at the top follows without a reload
        self.assertEqual(packets[-2:], [(85, struct.pack('<BIH', 240, level, 0)), (85, struct.pack('<BIH', 241, exp, 0))])
        self.assertEqual([reply['summary'][k + '_claimable'] for k in ('main', 'daily', 'event')], [0, 0, 0])
        self.assertEqual(reply['summary']['ach_claimable'], 2)          # the other screen is untouched

    def test_claims_that_unlock_the_next_mission_are_followed(self):
        with patch.object(quest_service, '_eval_quest_progress', lambda qt, ctx: 10 ** 9):
            before = self._account()
            reply, _ = self._send(action='claim_all', scope='quests')
            self.assertTrue(reply['ok'], reply)
            self._check_paid(before, reply)
            chained = [i for i, q in self.cat.quests.items() if q.is_active_at(NOW) and q.pre_quest_id and q.start_level <= 1]
            self.assertTrue(chained)
            with storage.connection() as db:
                claimed = {r[0] for r in db.execute("SELECT quest_id FROM quest_progress_v1 WHERE profile_id=? "
                                                    "AND state='claimed'", (self.pid,))}
            self.assertEqual(reply['claimed_count'], len(claimed))
            self.assertTrue(claimed & set(chained))
            self.assertEqual(reply['summary']['total_claimable'], reply['summary']['ach_claimable'])

    def test_achievements_pay_score_honor_and_xu_khoa(self):
        picked = [i for i, a in sorted(self.cat.achievements.items()) if a.supported and a.score > 0][:5]
        self._finish(*self._pick('currency', 1), achievements=picked)
        before = self._account()
        reply, _ = self._send(action='claim_all', scope='achievements')
        self.assertEqual(reply['claimed_count'], len(picked))
        self.assertEqual(reply['score_granted'], sum(self.cat.achievements[i].score for i in picked))
        self.assertEqual(len(reply['honors']), sum(bool(self.cat.achievements[i].honor_id) for i in picked))
        self._check_paid(before, reply)
        self.assertEqual(reply['summary']['achievement_score'], reply['score_granted'])
        self.assertGreaterEqual(reply['summary']['total_claimable'], 1)

    def test_double_click_and_two_tabs_pay_once(self):
        self._finish(*self._pick('item', 3))
        before, replies = self._account(), []
        tabs = [threading.Thread(target=lambda: replies.append(self._send(dict(self.state), action='claim_all', scope='quests')[0]))
                for _ in range(2)]
        for tab in tabs:
            tab.start()
        for tab in tabs:
            tab.join()
        replies.append(self._send(action='claim_all', scope='quests')[0])
        self.assertTrue(all(r['ok'] for r in replies), replies)
        paid = [r for r in replies if r['claimed_count']]
        self.assertEqual(len(paid), 1)
        self._check_paid(before, paid[0])

    def test_one_mission_that_does_not_fit_is_reported_and_the_rest_is_paid(self):
        item = next(i for i in self._pick('item', 1))
        self.assertTrue(any(r.kind == 'item' and self.cat.item_catalog[f'item:{r.id}']['container'] == 3
                            for r in self.cat.quests[item].rewards))
        coins = [i for i in self._pick('currency', 20) if all(r.kind != 'item' for r in self.cat.quests[i].rewards)][:3]
        self._finish(item, *coins)
        full = {str(c): [] for c in (2, 4, 5, 6, 7, 9, 10)}
        full['3'] = [dict(dict.fromkeys(inventory.FIELDS, 0), uuid=f'full-{s}', template_id=3000264, count=9999, slot_no=s)
                     for s in range(135)]
        with storage.connection(write=True) as db:
            self._set(db, inventory.SETTING, full)
        before = self._account()
        reply, _ = self._send(action='claim_all', scope='quests')
        self.assertTrue(reply['ok'])
        self.assertEqual([f['id'] for f in reply['failed']], [item])
        self.assertIn('Túi không đủ chỗ', reply['failed'][0]['message'])
        self.assertGreaterEqual(reply['claimed_count'], len(coins))
        self._check_paid(before, reply)
        with storage.connection(write=True) as db:                     # make room: the mission is still there
            self._set(db, inventory.SETTING, dict(full, **{'3': []}))
        single, _ = self._send(action='claim_quest', quest_id=item)
        self.assertEqual((single['ok'], single['already_claimed']), (True, False))

    def test_a_crash_in_the_middle_pays_nothing(self):
        self._finish(*self._pick('exp', 3))
        before, state, real, calls = self._account(), dict(self.state), quest_service.claim_quest, []

        def broken(*args, **kwargs):
            calls.append(1)
            if len(calls) == 3:
                raise RuntimeError('boom')
            return real(*args, **kwargs)
        with patch.object(quest_service, 'claim_quest', broken), self.assertRaises(RuntimeError):
            self._send(action='claim_all', scope='quests')
        self.assertEqual((self._account(), self.state), (before, state))
        self.assertGreaterEqual(self._send(action='claim_all', scope='quests')[0]['claimed_count'], 3)

    def test_bad_scope_is_refused(self):
        self.assertFalse(self._send(action='claim_all', scope='all')[0]['ok'])


if __name__ == '__main__':
    unittest.main()
