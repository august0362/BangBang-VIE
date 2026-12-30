"""Tài khoản admin có ví đầy và VIP 6; mọi người khác VIP 0.

Dùng bản chép của database, không ghi vào dữ liệu thật.
"""
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from bangbang.persistence import storage  # noqa: E402
from bangbang.services import admin_perks, character_service, cosmetic_shop_service, inventory_service, mail_rewards  # noqa: E402


class AdminPerksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(storage.close_cached_connections)
        source = os.environ.get('BB_DATABASE') or str(ROOT / 'data/bangbang.sqlite3')
        path = Path(self.tmp.name) / 'copy.sqlite3'
        shutil.copyfile(source, path)
        env = patch.dict(os.environ, {'BB_DATABASE': str(path)})
        env.start()
        self.addCleanup(env.stop)
        with storage.connection(write=True) as db:
            db.execute('DELETE FROM settings WHERE name=?', (admin_perks.VIP_RESET,))
            for name in ('admin', 'nguoithuong'):
                if not db.execute('SELECT 1 FROM users WHERE username=?', (name,)).fetchone():
                    db.execute('INSERT INTO users VALUES (?,?,?,?)', (name, '', '', 0))
        self.admin = character_service.for_username('admin')
        self.other = character_service.for_username('nguoithuong')

    def wallet(self, ident, db):
        with storage.for_profile(ident):
            return cosmetic_shop_service.snapshot(db)

    def level(self, ident, db):
        return json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (ident,)).fetchone()[0])['vip_level']

    def test_admin_wallet_is_full_again_after_spending(self):
        with storage.connection(write=True) as db:
            wallet = self.wallet(self.admin, db)
            self.assertEqual(wallet['currency'][:3], [admin_perks.FULL_WALLET] * 3)
            wallet['currency'][1] -= 5_000_000
            with storage.for_profile(self.admin):
                cosmetic_shop_service._set(db, cosmetic_shop_service.PROFILE, wallet)
            self.assertEqual(self.wallet(self.admin, db)['currency'][:3], [admin_perks.FULL_WALLET] * 3)
            self.assertLess(max(self.wallet(self.other, db)['currency']), admin_perks.FULL_WALLET)

    def test_materials_are_refilled_without_touching_other_items(self):
        with storage.connection(write=True) as db, storage.for_profile(self.admin):
            before = inventory_service.load(db)
            admin_perks.refill_materials(db, self.admin)
            after = inventory_service.load(db)
            for container, items in before.items():
                kept = {item['uuid']: item for item in after[container]}
                for item in items:
                    self.assertGreaterEqual(kept[item['uuid']]['count'], item['count'])
            # One full stack per material. A later reward can occupy a second,
            # partial stack and must not hide the first or be refilled itself.
            for entry in mail_rewards.catalog(db).values():
                if entry['category'] != 'material':
                    continue
                bag = str(entry['container'])
                stacks = [item for item in after[bag] if item['template_id'] == entry['id']]
                self.assertTrue(stacks, entry['name'])
                self.assertGreaterEqual(max(item['count'] for item in stacks), entry['stack_max'], entry['name'])
                previous = [item for item in before.get(bag, []) if item['template_id'] == entry['id']]
                self.assertEqual(len(stacks), max(1, len(previous)), entry['name'])
                counts = {item['uuid']: item['count'] for item in stacks}
                for item in previous[1:]:
                    self.assertEqual(counts[item['uuid']], item['count'], entry['name'])
            for container, items in after.items():
                slots = [item['slot_no'] for item in items]
                if container in ('2', '3'):
                    self.assertEqual(len(slots), len(set(slots)))
            admin_perks.refill_materials(db, self.admin)
            self.assertEqual(sum(map(len, inventory_service.load(db).values())), sum(map(len, after.values())))

    def test_only_admin_keeps_vip_and_the_reset_runs_once(self):
        with storage.connection(write=True) as db:
            db.execute("DELETE FROM settings WHERE name=?", (admin_perks.VIP_RESET,))
            admin_perks.reset_vip(db)
            for ident, in db.execute('SELECT profile_id FROM worlds').fetchall():
                self.assertEqual(self.level(ident, db), 6 if ident == self.admin else 0)
            state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (self.other,)).fetchone()[0])
            db.execute('UPDATE worlds SET state=? WHERE profile_id=?', (json.dumps({**state, 'vip_level': 3}), self.other))
            admin_perks.reset_vip(db)
            self.assertEqual(self.level(self.other, db), 3)

    def test_login_packet_carries_the_level(self):
        with storage.connection() as db:
            body = next(bytes(row[0])[8:] for row in db.execute('SELECT frame FROM lobby_frames')
                        if struct.unpack_from('<H', bytes(row[0]), 2)[0] == 1016)
            state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (self.admin,)).fetchone()[0])
        for level, points in ((6, 15000), (0, 0)):
            with storage.for_profile(self.admin):
                sent = character_service.login_payload(1016, body, {**state, 'vip_level': level})
            self.assertEqual(struct.unpack_from('<I', sent, 46)[0], points)
            self.assertEqual(struct.unpack_from('<I', sent, 6)[0] > time.time(), level > 0)


if __name__ == '__main__':
    unittest.main()
