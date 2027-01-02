"""Quà tri ân admin trong thư và lần thu hồi tank. Dùng bản chép của database, không ghi vào dữ liệu thật."""
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from bangbang.persistence import storage  # noqa: E402
from bangbang.services import (  # noqa: E402
    character_service, cosmetic_shop_service, inventory_service, mail_rewards, mail_service, military_rank,
    prebattle_selection, starter_profile)

COMBO = {'kind': 'combo', 'id': 1, 'quantity': 1}
STARTERS = set(json.loads((ROOT / 'config/vie_starter.json').read_text(encoding='utf-8'))['starter_tank_ids'])
KEEPER = 'violypic1997'


class Base(unittest.TestCase):
    NAMES = ('admin', KEEPER, 'nguoicu')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(storage.close_cached_connections)
        path = Path(self.tmp.name) / 'copy.sqlite3'
        shutil.copyfile(os.environ.get('BB_DATABASE') or ROOT / 'data/bangbang.sqlite3', path)
        env = patch.dict(os.environ, {'BB_DATABASE': str(path)})
        env.start()
        self.addCleanup(env.stop)
        self.prepare()
        character_service.initialize()
        mail_service.initialize(start_worker=False)

    def prepare(self):
        """Đưa bản chép về đúng trạng thái trước khi thu hồi: ai cũng có đủ tank."""
        with storage.connection(write=True) as db:
            db.execute('DELETE FROM settings WHERE name=?', (starter_profile.TANK_REVOKE,))
            db.execute(f'DROP TABLE IF EXISTS {starter_profile.REVOKED_TANKS}')
            profile = json.loads(db.execute("SELECT value FROM settings WHERE name='starter_profile_v1'").fetchone()[0])
            profile.update(unlock_all_active_tanks_lv1=True, starter_tank_ids=[10000019, 10000042])
            db.execute("UPDATE settings SET value=? WHERE name='starter_profile_v1'", (json.dumps(profile),))
            for name in self.NAMES:
                if not db.execute('SELECT 1 FROM users WHERE username=?', (name,)).fetchone():
                    db.execute('INSERT INTO users VALUES (?,?,?,?)', (name, '', '', 0))
        self.ids = {name: character_service.for_username(name) for name in self.NAMES}
        with storage.connection(write=True) as db:
            starter_profile.grant_missing_tanks(db)

    def garage(self, name):
        with storage.connection() as db:
            return {int(r[0]): json.loads(r[1]) for r in db.execute(
                'SELECT tank_id,data FROM garage WHERE profile_id=? ORDER BY ordinal', (self.ids[name],))}

    def state(self, name):
        with storage.connection() as db:
            return json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (self.ids[name],)).fetchone()[0])

    def edit(self, name, *, tank=None, **fields):
        """Sửa dữ liệu một tank (``tank``) hoặc trạng thái nhân vật."""
        with storage.connection(write=True) as db:
            if tank:
                row = json.loads(db.execute('SELECT data FROM garage WHERE profile_id=? AND tank_id=?',
                                            (self.ids[name], tank)).fetchone()[0])
                db.execute('UPDATE garage SET data=? WHERE profile_id=? AND tank_id=?',
                           (json.dumps({**row, **fields}), self.ids[name], tank))
            else:
                state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (self.ids[name],)).fetchone()[0])
                db.execute('UPDATE worlds SET state=? WHERE profile_id=?',
                           (json.dumps({**state, **fields}), self.ids[name]))


class RevokeTest(Base):
    def prepare(self):
        super().prepare()
        self.all = set(self.garage('nguoicu'))
        self.assertGreater(len(self.all), 80)
        self.edit('nguoicu', tank=10000034, level=3, halo_id=5500002)
        self.edit('nguoicu', tank=10000002, level=5)
        self.edit('nguoicu', selected_tank_uuid=f"char-{self.ids['nguoicu']}-tank-10000002", tank_id=10000002, tank_level=5,
                  match_tank_uuid='x', room={'room_id': 1}, battle={'match_uuid': 'x'})
        self.before = {name: (self.garage(name), self.state(name)) for name in self.NAMES}
        with storage.connection() as db:
            self.settings = dict(tuple(r) for r in db.execute(
                "SELECT name,value FROM settings WHERE name LIKE 'profile:%'"))

    def test_only_starter_tanks_stay_and_admin_and_keeper_are_untouched(self):
        for name in ('admin', KEEPER):
            self.assertEqual(self.garage(name), self.before[name][0], name)
            self.assertEqual(self.state(name), self.before[name][1], name)
        old, now = self.before['nguoicu'][0], self.garage('nguoicu')
        self.assertEqual(set(now), STARTERS)
        self.assertEqual(now, {t: old[t] for t in STARTERS})
        self.assertEqual(now[10000034]['level'], 3)
        state = self.state('nguoicu')
        self.assertEqual((state['tank_id'], state['tank_level'], state['selected_tank_uuid'], state['halo_id']),
                         (10000034, 3, now[10000034]['uuid'], 5500002))
        self.assertIsNone(state['room'])
        self.assertIsNone(state['battle'])
        self.assertNotIn('match_tank_uuid', state)
        self.assertEqual(state['military_star'], 2)
        with storage.connection() as db:
            self.assertEqual(military_rank.rank_stamp(db, self.ids['nguoicu'])['stars'], 2)
            # Tiền, túi, skin và mọi dữ liệu riêng khác giữ nguyên.
            self.assertEqual(self.settings, dict(tuple(r) for r in db.execute(
                "SELECT name,value FROM settings WHERE name LIKE 'profile:%'")))

    def test_runs_once_and_new_players_get_only_starters(self):
        with storage.connection(write=True) as db:
            db.execute('INSERT INTO users VALUES (?,?,?,?)', ('nguoimoi', '', '', 0))
        self.ids['nguoimoi'] = character_service.for_username('nguoimoi')
        self.assertEqual(set(self.garage('nguoimoi')), STARTERS)
        with storage.connection(write=True) as db:
            row = db.execute('SELECT data FROM garage WHERE profile_id=? LIMIT 1', (self.ids['nguoicu'],)).fetchone()[0]
            db.execute('INSERT INTO garage VALUES (?,?,?,?,?)', (self.ids['nguoicu'], 900, 'mua-tank', 10000003,
                       json.dumps({**json.loads(row), 'uuid': 'mua-tank', 'tank_id': 10000003})))
        character_service.initialize()  # Khởi động lại: tank mua sau đó không bị lấy.
        self.assertEqual(set(self.garage('nguoicu')), STARTERS | {10000003})
        self.assertEqual(set(self.garage('admin')), self.all)

    def test_restore_gives_back_the_same_tanks(self):
        with storage.connection(write=True) as db:
            self.assertEqual(starter_profile.restore_revoked_tanks(db, ['khongco']), 0)
            self.assertEqual(starter_profile.restore_revoked_tanks(db, ['NguoiCu']), len(self.all) - len(STARTERS))
            self.assertEqual(starter_profile.restore_revoked_tanks(db, ['nguoicu']), 0)
        self.assertEqual(self.garage('nguoicu'), self.before['nguoicu'][0])
        self.assertEqual(self.state('nguoicu')['military_star'], 6)
        character_service.initialize()
        self.assertEqual(set(self.garage('nguoicu')), self.all)

    def test_choosing_a_tank_before_battle_works_with_the_starters(self):
        with storage.for_profile(self.ids['nguoicu']):
            records, state = storage.garage(), self.state('nguoicu')
        self.assertEqual({r['tank_id'] for r in records}, STARTERS)
        state['room'] = {'room_id': 7, 'room_type': 1}
        prebattle_selection.begin(state, records)
        pick = lambda tank: prebattle_selection.select(state, struct.pack('<IIIB', 7, tank, 0, 1), records, self.all)
        self.assertEqual(pick(10000072)['tank_id'], 10000072)
        with self.assertRaises(ValueError):
            pick(10000002)
        prebattle_selection.restore_primary(state, records)
        self.assertEqual(state['tank_id'], 10000034)


class NoProfileTest(Base):
    def prepare(self):
        super().prepare()
        self.before = {name: self.garage(name) for name in self.NAMES}
        with storage.connection(write=True) as db:
            db.execute("DELETE FROM settings WHERE name='starter_profile_v1'")

    def test_database_without_starter_profile_is_left_alone(self):
        self.assertEqual({name: self.garage(name) for name in self.NAMES}, self.before)
        with storage.connection() as db:
            self.assertFalse(storage.table_exists(db, starter_profile.REVOKED_TANKS))


class ComboMailTest(Base):
    def payload(self, *rewards, name='nguoicu'):
        return dict(recipient={'id': self.ids[name], 'name': self.state(name)['name']}, subject='Tri ân', body='',
                    rewards=list(rewards))

    def send(self, *rewards, request='r1'):
        payload = self.payload(*rewards)
        with storage.connection(write=True) as db:
            return mail_service.send(db, payload, request, proof_checked=True)['mail_id']

    def ask(self, action, mail_id):
        raw = json.dumps(dict(v=1, request_id='q1', action=action, mail_id=mail_id)).encode()
        with storage.for_profile(self.ids['nguoicu']), storage.connection() as db:
            packets, error = mail_service.apply(self.state('nguoicu'), struct.pack('<H', len(raw)) + raw, db)
        reply = next(body for mid, body in packets if mid == mail_service.REPLY)
        return dict(packets), json.loads(reply[2:]), error

    def wallet(self):
        with storage.for_profile(self.ids['nguoicu']), storage.connection() as db:
            return cosmetic_shop_service.snapshot(db)['currency'][:3]

    def test_claim_gives_missing_tanks_and_money_once(self):
        self.edit('nguoicu', tank=10000034, level=4)
        before, money = self.garage('nguoicu'), self.wallet()
        mail_id = self.send(COMBO)
        _, reply, _ = self.ask('read', mail_id)
        gift = reply['mail']['rewards'][0]
        self.assertEqual(gift['name'], 'Quà tri ân admin')
        self.assertEqual(gift['contents'], [f"Toàn bộ tank hiện có ({len(self.garage('admin'))} tank)",
                                            '100.000 Xu khóa', '100.000 Xu vàng', '1.000.000 Bạc'])
        self.assertTrue(gift['icon_url'])
        packets, reply, error = self.ask('claim', mail_id)
        self.assertIsNone(error)
        after = self.garage('nguoicu')
        self.assertEqual(set(after), set(self.garage('admin')))
        self.assertEqual({t: after[t] for t in before}, before)  # Tank đã có giữ nguyên cấp.
        self.assertEqual([b - a for a, b in zip(money, self.wallet())], [100_000, 1_000_000, 100_000])
        self.assertLess(len(packets[1150]) + 8, 65535)
        print(f'\nGói kho {len(after)} tank: {len(packets[1150])} byte')
        _, reply, _ = self.ask('claim', mail_id)
        self.assertTrue(reply['already_claimed'])
        self.assertEqual(self.garage('nguoicu'), after)
        self.assertEqual([b - a for a, b in zip(money, self.wallet())], [100_000, 1_000_000, 100_000])

    def test_combo_works_when_everything_is_owned_or_sent_beside_other_gifts(self):
        first = self.send(COMBO, {'kind': 'tank', 'id': 10000002, 'quantity': 1},
                          {'kind': 'currency', 'id': 'cash', 'quantity': 5})
        money = self.wallet()
        self.assertIsNone(self.ask('claim', first)[2])
        tanks = self.garage('nguoicu')
        second = self.send(COMBO, request='r2')
        self.assertIsNone(self.ask('claim', second)[2])
        self.assertEqual(self.garage('nguoicu'), tanks)
        self.assertEqual(self.wallet()[0] - money[0], 200_005)

    def test_nothing_is_given_when_one_part_fails(self):
        mail_id = self.send(COMBO)
        with storage.for_profile(self.ids['nguoicu']), storage.connection(write=True) as db:
            wallet = cosmetic_shop_service.snapshot(db)
            wallet['currency'][1] = mail_rewards.MAX_INT - 10
            cosmetic_shop_service._set(db, cosmetic_shop_service.PROFILE, wallet)
        before, money = self.garage('nguoicu'), self.wallet()
        _, reply, error = self.ask('claim', mail_id)
        self.assertTrue(error)
        self.assertEqual(reply['error']['code'], 'wallet_overflow')
        self.assertEqual((self.garage('nguoicu'), self.wallet()), (before, money))

    def test_one_per_mail_and_bulk(self):
        two, unknown = self.payload(dict(COMBO, quantity=2)), self.payload(dict(COMBO, id=99))
        one = self.payload(COMBO)
        people = [self.payload(name=n)['recipient'] for n in self.NAMES]
        with storage.connection() as db:
            for wrong in (two, unknown):
                with self.assertRaises(mail_rewards.RewardError):
                    mail_service.preview(db, wrong)
            bulk = mail_service.bulk_preview(db, dict(
                recipients=people, subject=one['subject'], body='', rewards=one['rewards']))
            self.assertEqual(bulk['eligible_count'], 3)
            self.assertEqual(bulk['rewards'][0]['category'], 'combo')


if __name__ == '__main__':
    unittest.main()
