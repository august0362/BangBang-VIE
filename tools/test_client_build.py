"""Bản client cũ bị từ chối, trận bot của bản cũ bị hủy. Dùng bản chép của database."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from bangbang.network import ws_bridge  # noqa: E402
from bangbang.persistence import storage  # noqa: E402
from bangbang.services import client_build  # noqa: E402


class HandshakeTest(unittest.TestCase):
    def status(self, query):
        sent = []
        handler = SimpleNamespace(path='/html5/ws?' + query, headers={}, send_error=lambda code, *_: sent.append(int(code)))
        with patch.object(ws_bridge, '_same_origin', return_value=True):
            ws_bridge.handle_websocket(handler, session={'username': 'u', 'cookie': 'c'}, store=None)
        return sent

    def test_only_the_current_build_passes(self):
        for role in ('AUTH', 'GATE', 'CHAT'):
            for query in (f'role={role}', f'role={role}&build=', f'role={role}&build=cu',
                          f'role={role}&build={client_build.current()}&build=cu'):
                self.assertEqual(self.status(query), [426], query)
            # The right build reaches the next check, which rejects this fake upgrade.
            self.assertEqual(self.status(f'role={role}&build={client_build.current()}'), [400])

    def test_page_carries_the_build(self):
        from bangbang.gameplay.modifiers.battle_levels import row
        page = client_build.game_page().decode()
        costs = page.split('name="bb-battle-exp" content="')[1].split('"')[0]
        self.assertEqual(json.loads(costs), [int(row(i)['nExp']) for i in range(1, 21)])
        self.assertNotIn(client_build.PLACEHOLDER, page)
        self.assertIn(f'<meta name="bb-runtime-build" content="{client_build.current()}">', page)


class CancelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(storage.close_cached_connections)
        path = Path(self.tmp.name) / 'copy.sqlite3'
        shutil.copyfile(os.environ.get('BB_DATABASE') or ROOT / 'data/bangbang.sqlite3', path)
        env = patch.dict(os.environ, {'BB_DATABASE': str(path)})
        env.start()
        self.addCleanup(env.stop)

    def test_update_cancels_solo_battle_and_restores_main_tank(self):
        with storage.connection(write=True) as db:
            ident = db.execute('SELECT profile_id FROM characters ORDER BY profile_id').fetchone()[0]
            state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (ident,)).fetchone()[0])
            tanks = [json.loads(r[0]) for r in db.execute(
                'SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal', (ident,))]
            main = next(t for t in tanks if t['tank_id'] == 10000019)
            other = next(t for t in tanks if t['tank_id'] == 10000072)
            state.pop('multiplayer_room_id', None)
            playing = dict(state, selected_tank_uuid=main['uuid'], match_tank_uuid=other['uuid'],
                           tank_id=other['tank_id'], room={'room_id': 5}, battle={'scene_id': 5})

            def begin():
                db.execute('UPDATE worlds SET state=?,arena=? WHERE profile_id=?', (json.dumps(playing), b'x', ident))

            def saved():
                raw, arena = db.execute('SELECT state,arena FROM worlds WHERE profile_id=?', (ident,)).fetchone()
                return json.loads(raw), arena

            db.execute('DELETE FROM settings WHERE name=?', (client_build.SETTING,))
            begin()
            self.assertGreaterEqual(client_build.cancel_outdated_battles(db), 1)
            after, arena = saved()
            self.assertIsNone(arena)
            self.assertEqual((after['room'], after['battle'], after['tank_id']), (None, None, 10000019))
            self.assertNotIn('match_tank_uuid', after)
            changed = {k for k in {*playing, *after} if playing.get(k) != after.get(k)}
            self.assertLessEqual(changed, {'room', 'battle', 'tank_id', 'match_tank_uuid', 'tank_selection', 'tank_level',
                                           'tank_strength', 'tank_ext', 'halo_id', 'skin_frame_type'})
            begin()  # Same build: an ordinary restart still resumes the battle.
            self.assertEqual(client_build.cancel_outdated_battles(db), 0)
            self.assertEqual(saved(), (playing, b'x'))


if __name__ == '__main__':
    unittest.main()
