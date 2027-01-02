import struct
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.gameplay.modes.pvp import pk_rules


class CombatTotalsTest(unittest.TestCase):
    def setUp(self):
        self.pk = dict(begin=0, end=900000, winner=1, scores={1: 0, 2: 0},
                       stats={1: [0]*21, 2: [0]*21}, finished=False)
        actors = {i: SimpleNamespace(id=i, camp=i, generation=0, hp=100,
                  info=dict(acct_id=i+10, tank_id=10000077, tank_level=1))
                  for i in (1, 2)}
        self.arena = SimpleNamespace(pk=self.pk, actors=actors, geometry=SimpleNamespace(id=19),
                                     scene_id=123, state={})
        self.target = actors[2]
        self.target.damage_credit = (1, 0)

    def change(self, value):
        before = self.target.hp
        self.target.hp = Decimal(value)
        pk_rules.record_hp(self.arena, self.target, before, 1000)

    def test_actual_hp_and_fractional_healing_survive_settlement(self):
        self.change(60)
        for hp in ('60.4', '60.8', '61.2', '61.6', '61.6'):
            self.change(hp)
        self.change(0)
        self.change(100)  # respawn
        self.pk['finished'] = True
        self.change(50)
        self.change(100)
        message, packet = pk_rules.settlement(self.arena)
        self.assertEqual(message, 1708)
        offset = struct.calcsize('<IIIBBBhhH')
        size = struct.calcsize('<IIH21i4hi7B4H5B')
        first = struct.unpack_from('<IIH21i', packet, offset)
        second = struct.unpack_from('<IIH21i', packet, offset + size)
        self.assertEqual(first[3+6], 102)
        self.assertEqual(second[3+13:3+15], (102, 2))

    def test_small_hits_are_rounded_only_after_summing(self):
        for hp in ('99.6', '99.2', '98.8', '98.4'):
            self.change(hp)
        self.assertEqual(self.pk['stats'][1][6], 2)
        self.assertEqual(self.pk['stats'][2][13], 2)
        self.arena.geometry.id = 201
        self.arena.player = self.target
        for hp in ('98', '97.6', '97.2', '96.8'):
            self.change(hp)
        self.assertEqual(self.pk['stats'][1][13], 2)

    def test_summon_damage_stays_out_of_the_tank_column(self):
        self.arena.actors[3] = SimpleNamespace(id=3, camp=1, generation=0, info={'owner': 1})
        self.target.damage_credit = (3, 0)
        self.change(73)
        self.target.damage_credit = (3, 1)  # stale hit
        self.change(40)
        self.assertEqual(self.pk['stats'][1][15], 27)
        self.assertEqual(self.pk['stats'][1][6], 0)
        self.assertEqual(self.pk['stats'][2][13], 60)
        self.assertEqual(self.pk['effort'][1]['damage'], 27)  # MVP counts what the summon did.


if __name__ == '__main__':
    unittest.main()
