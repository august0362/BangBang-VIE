"""Tài khoản cũ nhận đủ tank mở sau khi tạo nhân vật. Dùng bản chép của database."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from bangbang.persistence import storage  # noqa: E402
from bangbang.services import character_service, starter_profile  # noqa: E402

OPENED = {10000040, 10000072}  # Người Sói, Strike


class TankBackfillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(storage.close_cached_connections)
        path = Path(self.tmp.name) / 'copy.sqlite3'
        shutil.copyfile(os.environ.get('BB_DATABASE') or ROOT / 'data/bangbang.sqlite3', path)
        env = patch.dict(os.environ, {'BB_DATABASE': str(path)})
        env.start()
        self.addCleanup(env.stop)
        character_service.initialize()
        with storage.connection(write=True) as db:
            for name in ('admin', 'nguoicu'):
                if not db.execute('SELECT 1 FROM users WHERE username=?', (name,)).fetchone():
                    db.execute('INSERT INTO users VALUES (?,?,?,?)', (name, '', '', 0))
        self.idents = [character_service.for_username(name) for name in ('admin', 'nguoicu')]

    def rows(self, ident):
        with storage.connection() as db:
            return {int(r[0]): (r[1], r[2], r[3]) for r in db.execute(
                'SELECT tank_id,ordinal,uuid,data FROM garage WHERE profile_id=?', (ident,))}

    def world(self, ident):
        with storage.connection() as db:
            return db.execute('SELECT state FROM worlds WHERE profile_id=?', (ident,)).fetchone()[0]

    def drop_opened(self):
        with storage.connection(write=True) as db:
            db.execute('DELETE FROM garage WHERE tank_id IN (10000040,10000072)')

    def test_old_characters_get_opened_tanks_once_and_nothing_else_changes(self):
        self.drop_opened()
        before = {i: (self.rows(i), self.world(i)) for i in self.idents}
        character_service.initialize()
        for ident, (rows, world) in before.items():
            after = self.rows(ident)
            opened = OPENED if ident == self.idents[0] else {10000072}  # admin có mọi tank, người khác có tank khởi đầu
            self.assertEqual(set(after) - set(rows), opened)
            self.assertEqual({t: after[t] for t in rows}, rows)
            self.assertEqual(self.world(ident), world)
            for tank_id in opened:
                tank = json.loads(after[tank_id][2])
                self.assertEqual((tank['level'], tank['cont_type'], tank['tank_id']), (1, 0, tank_id))
                self.assertGreater(after[tank_id][0], max(r[0] for r in rows.values()))
            with storage.for_profile(ident):
                self.assertLessEqual(opened, {r['tank_id'] for r in storage.garage()})
        with storage.connection(write=True) as db:
            self.assertEqual(starter_profile.grant_missing_tanks(db), 0)

    def test_limited_profile_only_grants_its_own_list(self):
        self.drop_opened()
        with storage.connection(write=True) as db:
            profile = starter_profile.load_active_profile(db)
            self.assertIsNotNone(profile)
            profile.update(unlock_all_active_tanks_lv1=False, starter_tank_ids=[10000019])
            db.execute("UPDATE settings SET value=? WHERE name='starter_profile_v1'", (json.dumps(profile),))
        character_service.initialize()
        self.assertLessEqual(OPENED, set(self.rows(self.idents[0])))  # admin always owns every tank
        self.assertFalse(OPENED & set(self.rows(self.idents[1])))


if __name__ == '__main__':
    unittest.main()
