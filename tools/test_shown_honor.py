"""Danh hiệu hiển thị của từng người chơi, từ thao tác nhiệm vụ tới ghế phòng đội."""
import json
from pathlib import Path
import sqlite3
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.network.multiplayer_gate import MultiplayerGate
from bangbang.services import quest_service as quests
from bangbang.services.room_service import RoomHub


class ShownHonorTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        quests.ensure_schema(self.db)
        self.db.executemany('INSERT INTO quest_honors_v1 VALUES(?,?,?)', [(1, 42, 1), (2, 43, 1)])
        self.db.commit()
        catalog = SimpleNamespace(quests={}, achievements={}, honors={42: {'szName': 'Tiên phong'}})
        self.enterContext(patch.object(quests.quest_templates, 'load_catalog', return_value=catalog))

    def show(self, honor_id, profile=1):
        raw = json.dumps(dict(v=1, action='show_honor', request_id='r1', honor_id=honor_id)).encode()
        packets, extra = quests.handle_request(self.db, {'char_id': profile}, struct.pack('<H', len(raw)) + raw)
        self.assertEqual(extra, [])
        (mid, body), = packets
        self.assertEqual(mid, quests.REPLY)
        self.assertEqual(struct.unpack_from('<H', body)[0], len(body) - 2)
        return json.loads(body[2:])

    def test_locked_or_another_players_honor(self):
        self.assertTrue(self.show(42)['ok'])
        for hid in (43, 99):
            self.assertEqual(self.show(hid)['error']['code'], 'honor_locked')
            self.assertEqual(quests.shown_honor(self.db, 1), (42, 'Tiên phong'))
        self.assertEqual(quests.shown_honor(self.db, 2), (0, ''))

    def test_invalid_ids(self):
        for hid in (True, -1, 1.5, '42', None, 2**32):
            self.assertEqual(self.show(hid)['error']['code'], 'invalid_request')

    def test_show_then_hide(self):
        self.assertEqual(quests.shown_honor(self.db, 1), (0, ''))
        reply = self.show(42)
        self.assertEqual(reply['action'], 'show_honor')
        self.assertEqual(reply['summary']['shown_honor'], 42)
        self.assertEqual(quests.shown_honor(self.db, 1), (42, 'Tiên phong'))
        self.assertEqual(self.show(0)['summary']['shown_honor'], 0)
        self.assertEqual(quests.shown_honor(self.db, 1), (0, ''))
        self.assertFalse(self.db.in_transaction)

    def test_gate_registration_and_refresh_update_seat_and_loading_brief(self):
        hub = RoomHub()
        state = dict(char_id=1, char_uuid='c1', name='P1', level=8, vip_level=1, avatar=9,
                     decorate_id=12, military_star=33, tank_id=10000056, tank_level=1)
        wire = Mock()
        wire.serialize_player_brief.return_value = b''
        wire.serialize_other_brief.side_effect = lambda **fields: fields['honor_id']
        gate = MultiplayerGate(Mock(), state, self.db, wire, Mock(), hub=hub)
        self.assertTrue(self.show(42)['ok'])
        with patch.object(gate, '_freeze_build'):
            gate._register()
        hub.open_rank_party(1, gate.generation)
        for hid, name in [(42, 'Tiên phong'), (0, ''), (42, 'Tiên phong')]:
            if hid != state['honor_id']:
                self.assertTrue(self.show(hid)['ok'])
                gate._refresh_profile()
            room = hub.room_for(1, gate.generation)
            seat = room['seats'][0]
            self.assertEqual((seat['avatar_id'], seat['decorate_id'], seat['military_star']), (9, 12, 33))
            self.assertEqual((seat['honor_id'], seat['honor_name']), (hid, name))
            self.assertEqual(room['members'][0]['private']['other_brief'], hid)


if __name__ == '__main__':
    unittest.main()
