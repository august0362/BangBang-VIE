"""Level, EXP and the result screen after a shared match, on a copy of the database."""
from __future__ import annotations

import json
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

from bangbang.gameplay.modes.pvp import pk_rules
from bangbang.persistence import async_checkpoint, storage
from bangbang.services import cosmetic_shop_service as shop
from bangbang.services import inventory_service as inventory
from bangbang.services import quest_service, quest_templates, ranked_service
from bangbang.services.match_rewards import NORMAL_MATCH_REWARDS
from bangbang.services.multiplayer_battle import BattleService

WINNER, LOSER = 777101, 777102


def rows_of(packet):
    """Account -> (EXP, Bạc, Xu khóa, items) as the client reads S1708."""
    assert packet[0] == 1708
    body, out = packet[1], {}
    head = struct.calcsize('<IIIBBBhhH')
    count, pos = struct.unpack_from('<H', body, head - 2)[0], head
    for _ in range(count):
        acct, _tank, size = struct.unpack_from('<IIH', body, pos)
        stats = struct.unpack_from(f'<{size}i', body, pos + 10)
        pos += 10 + size * 4 + struct.calcsize('<4hi7B')
        vectors = []
        for fmt in ('<ii', '<ii', '<ii', '<IiBi'):
            n, = struct.unpack_from('<H', body, pos)
            step = struct.calcsize(fmt)
            vectors.append([struct.unpack_from(fmt, body, pos + 2 + i * step) for i in range(n)])
            pos += 2 + n * step
        pos += 5
        exp, golden, xu_khoa, items = vectors
        assert sum(v for _, v in exp) == stats[10] and sum(v for _, v in golden) == stats[11]
        out[acct] = (stats[10], stats[11], sum(v for _, v in xu_khoa), [row[:2] for row in items])
    struct.unpack_from('<HffB7IH', body, pos)  # the tail must still start here
    uid_size, = struct.unpack_from('<H', body, pos + struct.calcsize('<HffB7I'))
    assert pos + struct.calcsize('<HffB7IH') + uid_size == len(body)
    return out


class MatchProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='bb-progress-test-'))
        shutil.copy2(ROOT / 'data' / 'bangbang.sqlite3', self.tmp / 'bangbang.sqlite3')
        self.env = patch.dict('os.environ', {'BB_DATABASE': str(self.tmp / 'bangbang.sqlite3')})
        self.env.start()
        storage._resolved_database.cache_clear()
        self.sessions = {WINNER: self._seed(WINNER, 1, 1), LOSER: self._seed(LOSER, 2, 2)}
        self.battles = BattleService()
        self.battles._finish_now = self._finish_now

    def tearDown(self):
        self.battles.close()
        async_checkpoint.writer.flush()
        storage.close_cached_connections()
        self.env.stop()
        storage._resolved_database.cache_clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed(self, pid, camp, object_id):
        state = {
            'char_id': pid, 'char_uuid': f'char-{pid}', 'name': f'p{pid}', 'level': 1, 'exp': 0, 'sex': 1,
            'tank_id': 10000019, 'tank_level': 1, 'tank_ext': 0, 'avatar': 0, 'decorate_id': 0, 'halo_id': 0,
            'vip_level': 0, 'multiplayer_object_id': object_id, 'room': {'map_id': 19, 'camp': camp}, 'battle': None,
        }
        with storage.connection(write=True) as db:
            db.execute('INSERT INTO users VALUES(?,?,?,?)', (f'u{pid}', 's', 'p', 1700000000))
            db.execute('INSERT INTO worlds(profile_id,state,arena,updated_ms) VALUES(?,?,NULL,0)', (pid, json.dumps(state)))
            db.execute('INSERT INTO characters(profile_id,username) VALUES(?,?)', (pid, f'u{pid}'))
            for key, value in ((shop.PROFILE, {'avatar': 0, 'decorate': 0, 'currency': [0] * 6}),
                               (inventory.SETTING, {str(n): [] for n in (2, 3, 4, 5, 6, 7, 9, 10)})):
                db.execute('INSERT INTO settings(name,value) VALUES(?,?)', (storage.setting_key(key, pid), json.dumps(value)))
        return state

    def _saved_exp(self, pid):
        with storage.connection() as db:
            return json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (pid,)).fetchone()[0])['exp']

    def _mission(self, pid, exp):
        with storage.connection(write=True) as db:
            quest_service._grant_exp(db, pid, self.sessions[pid], exp, quest_templates.load_catalog(db))

    def _start(self):
        room = {'map_id': 19, 'room_type': 2, 'owner_id': WINNER, 'mode_key': 'pk_robo'}
        self.battles.start(990001, room, self.sessions, [])
        for pid, session in self.sessions.items():
            self.assertTrue(self.battles.bind(pid, session))

    def _finish_now(self):
        match = self.battles.matches[990001]
        match.phase = 'battle'
        match.arena.pk['scores'][1] = 25
        self.battles._commit_and_publish(match, pk_rules.finish(match.arena, match.clock()))
        return pk_rules.settlement(match.arena)

    def test_exp_survives_the_match_a_reconnect_and_missions(self):
        self._start()
        self._mission(WINNER, 40)
        # Routine checkpoint of a match that still holds the EXP from its start.
        match = self.battles.matches[990001]
        self.battles._call('enqueue_async_persist', match, time.monotonic())
        async_checkpoint.writer.flush(('mp_match', 990001))
        self.assertEqual(self._saved_exp(WINNER), 40)
        # Reconnect with a session that was read before the mission.
        self.sessions[WINNER]['exp'] = 0
        self.battles.bind(WINNER, self.sessions[WINNER])
        self.assertEqual(self.sessions[WINNER]['exp'], 40)

        self.battles._call('finish_now')
        won, lost = NORMAL_MATCH_REWARDS['win'][2], NORMAL_MATCH_REWARDS['loss'][2]
        self.assertEqual((self._saved_exp(WINNER), self._saved_exp(LOSER)), (40 + won, lost))
        self._mission(WINNER, 7)  # claimed on the result screen
        projected = self.battles.leave(WINNER)
        self.assertEqual((projected['exp'], self._saved_exp(WINNER)), (47 + won, 47 + won))
        self.assertEqual(self.battles.leave(LOSER)['exp'], lost)
        self.assertEqual(self._saved_exp(LOSER), lost)

    def test_level_up_is_kept_and_sent(self):
        self._mission(WINNER, 1)
        with storage.connection() as db:
            need = quest_templates.load_catalog(db).char_level_exp[1]
        self._mission(WINNER, need - 2)
        self._start()
        self.battles._call('finish_now')
        projected = self.battles.leave(WINNER)
        gained = NORMAL_MATCH_REWARDS['win'][2] - 1
        self.assertEqual((projected['level'], projected['exp']), (2, gained))
        fields = [struct.unpack('<BIH', body)[:2] for mid, body in ranked_service.update_packets(projected) if mid == 85]
        self.assertIn((240, 2), fields)
        self.assertIn((241, gained), fields)

    def test_result_screen_gets_what_was_paid_for_win_and_loss(self):
        self._start()
        shown = rows_of(self.battles._call('finish_now'))
        for pid, outcome in ((WINNER, 'win'), (LOSER, 'loss')):
            xu_khoa, golden, exp = NORMAL_MATCH_REWARDS[outcome]
            with storage.connection() as db, storage.for_profile(pid):
                wallet = shop._get(db, shop.PROFILE)['currency']
            self.assertEqual(shown[pid], (exp, wallet[1], wallet[2], []))
            self.assertEqual(wallet[1], golden)
            self.assertGreaterEqual(wallet[2], xu_khoa)

    def test_result_screen_items_leave_out_what_a_full_bag_refused(self):
        self._start()
        arena = self.battles.matches[990001].arena
        arena.result_summaries = {LOSER: {'entertainment_rewards': {
            'xu_khoa': 60, 'exp': 25, 'items': [{'item_id': 3000052, 'count': 1}, {'item_id': 3000001, 'count': 2}],
            'items_bag_full': [{'item_id': 3000001, 'count': 2}]}}}
        self.assertEqual(rows_of(pk_rules.settlement(arena)),
                         {WINNER: (0, 0, 0, []), LOSER: (25, 0, 60, [(3000052, 1)])})


if __name__ == '__main__':
    unittest.main(verbosity=2)
