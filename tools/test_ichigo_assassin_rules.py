"""Ichigo click-only Kiem Ap; Assassin 8 s stealth, 10 s cooldown, two-use R refreshed by kills.

Run from the project root:  python -m unittest tools.test_ichigo_assassin_rules -v
"""
import random
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks import assassin, ichigo

PLAYER = (500, 540)


class Base(unittest.TestCase):
    tank_id = 0

    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=self.tank_id, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=10000019, tank_level=1, name='Opponent', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player = self.arena.player
        self.player.position = PLAYER
        self.target = self.arena.bot
        self.target.position = (600, 540)
        p = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        p.start(); self.addCleanup(p.stop)

    def now(self):
        return self.clock()

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def cast(self, slot, x, y=540, auto=False):
        request = struct.pack('<IIBhh', self.arena.scene_id, 0, slot, x, y) + (b'\x01' if auto else b'')
        return self.arena.handle_for(self.player.id, 503, request)


class IchigoTest(Base):
    tank_id = 10000064

    def test_auto_fire_keeps_empower_click_spends_it(self):
        self.assertIsInstance(self.player, ichigo.IchigoActions)
        self.player._empower(self.now())
        self.player.cooldowns[0] = 0
        self.assertTrue(self.cast(0, 700, auto=True))
        self.assertTrue(self.player.has_buff(339111, self.now()), 'auto-fire must not spend Kiem Ap')
        self.assertFalse(self.player.auto_basic)
        self.tick(2000)
        self.player.cooldowns[0] = 0
        self.player.position, self.player.motion = PLAYER, None
        self.cast(0, 700)
        self.assertFalse(self.player.has_buff(339111, self.now()), 'a click spends Kiem Ap')

    def slash_at(self, distance, roll):
        self.target.position = (PLAYER[0]+distance, 540)
        self.player.position, self.player.motion = PLAYER, None
        self.player._empower(self.now())
        self.player.cooldowns[0] = 0
        hp = self.target.hp
        with patch.object(self.arena.rng, 'random', return_value=roll):
            self.cast(0, PLAYER[0]+408)
        return hp-self.target.hp, self.target.has_buff(339122, self.now())

    def test_edge_raises_crit_and_stun(self):
        near_dmg, near_stun = self.slash_at(40, .5)
        self.tick(3000); self.target.hp = self.target.max_hp
        far_dmg, far_stun = self.slash_at(400, .5)
        self.assertFalse(near_stun)
        self.assertTrue(far_stun)
        self.assertGreater(float(far_dmg), float(near_dmg)*1.6, 'edge hit at roll .5 must crit (x2)')
        row = self.target.active_buffs[(self.target.id, 339122)]
        self.assertEqual(row[1]-self.now(), 750)

    def test_edge_stun_capped_at_70(self):
        _, stun = self.slash_at(408, .71)
        self.assertFalse(stun)

    def test_empower_held_until_spent(self):
        self.player._empower(self.now())
        self.tick(20000)
        self.assertTrue(self.player.has_buff(339111, self.now()))

    def test_click_spends_both_charges_and_dispel_clears(self):
        now = self.now()
        for _ in range(3): self.player._empower(now)
        self.assertEqual(self.player.kiem, [False, False])
        self.assertEqual(self.player.buff_stacks[339111], 2)
        self.player._buff(339308, now)
        self.player._empower(now)
        self.assertEqual(self.player.kiem, [True, True])
        self.assertEqual(self.player.buff_stacks[339131], 2)
        self.player.remove_buff(339308, now)
        self.player.cooldowns[0] = 0
        self.player.position, self.player.motion = PLAYER, None
        self.cast(0, PLAYER[0]+408)
        self.assertEqual(self.player.kiem, [])  # One click spends both.
        self.assertFalse(self.player.has_buff(339111, self.now()))
        self.assertFalse(self.player.has_buff(339131, self.now()))
        self.player._buff(339308, self.now()); self.player._empower(self.now())
        self.player.remove_buff(339111, self.now())  # dispel/death path
        self.assertEqual(self.player.kiem, [])
        self.assertFalse(self.player.has_buff(339131, self.now()))

    def test_super_kiem_in_bankai(self):
        now = self.now()
        self.player._empower(now)
        self.assertFalse(self.player.super_kiem)
        self.player._buff(339308, now)
        self.player._empower(now)  # Bankai start upgrades the held empower.
        self.assertTrue(self.player.super_kiem)
        self.player.remove_buff(339308, now)  # Bankai ends: still super once.
        self.assertTrue(self.player.super_kiem)
        self.target.position = (PLAYER[0]+400, 540)
        self.player.position, self.player.motion = PLAYER, None
        self.player.cooldowns[0] = 0
        hp = self.target.hp
        with patch.object(self.arena.rng, 'random', return_value=.5):
            packets = self.cast(0, PLAYER[0]+408)
        sup_dmg = float(hp-self.target.hp)
        self.assertEqual(self.player.kiem, [])
        self.assertIn(struct.pack('<I', 339401), b''.join(p[1] if isinstance(p, tuple) else p for p in packets if isinstance(p, (bytes, tuple)) and isinstance(p[1] if isinstance(p, tuple) else p, bytes)))
        self.tick(3000); self.target.hp = self.target.max_hp
        normal_dmg, _ = self.slash_at(400, .5)
        self.assertAlmostEqual(sup_dmg/float(normal_dmg), 1.25*2, delta=.16)

    def test_one_click_slashes_once_per_charge(self):
        one, _ = self.slash_at(40, .99)
        self.tick(3000); self.target.hp = self.target.max_hp
        self.player._empower(self.now())
        two, _ = self.slash_at(40, .99)
        self.assertEqual(self.player.kiem, [])
        self.assertAlmostEqual(float(two)/float(one), 2, delta=.1)

    def test_auto_flag_ignored_for_other_slots(self):
        self.player.cooldowns[10] = 0
        self.assertEqual(self.cast(10, 700, auto=True), [])


class AssassinTest(Base):
    tank_id = 10000048

    def test_stealth_lasts_8s_cooldown_10s(self):
        self.assertIsInstance(self.player, assassin.AssassinActions)
        self.cast(1, 500)
        self.assertTrue(self.player.has_buff(322201, self.now()))
        self.assertEqual(self.player.cooldowns[1] - self.now(), self.player.skill_cooldown(10000, 1))
        self.tick(7900)
        self.assertTrue(self.player.has_buff(322201, self.now()))
        self.tick(200)
        self.assertFalse(self.player.has_buff(322201, self.now()))

    def test_renew_stealth_after_kill_without_a_visible_fade(self):
        self.cast(1, 500)
        self.tick(1500)
        self.assertFalse(self.cast(1, 500))
        self.target.hp = 1
        self.player._deal(10**6, self.target, self.now(), self.player.generation)
        self.assertTrue(self.cast(1, 500))
        self.assertFalse(self.player.has_buff(322202, self.now()))
        self.assertTrue(self.player.is_untargetable())
        self.tick(7000)
        self.assertTrue(self.player.has_buff(322201, self.now()))
        self.tick(1100)
        self.assertFalse(self.player.has_buff(322201, self.now()))

    def test_r_two_uses_refreshed_only_by_kill(self):
        for left in (1, 0):
            self.assertTrue(self.cast(10, 700))
            self.assertEqual(self.player.r_count, left)
            self.assertEqual(struct.unpack_from('<IBb', self.player._cooldown(10)[1]), (322401,10,left))
            self.tick(200)
        self.tick(30000)
        self.assertEqual(self.player.r_count, 0, 'R must not come back with time')
        self.assertEqual(self.cast(10, 700), [])
        self.target.hp = 1
        self.player._deal(10**6, self.target, self.now(), self.player.generation)
        self.assertFalse(self.target.alive)
        self.assertEqual(self.player.r_count, 2)
        self.assertEqual(self.player.cooldowns[1], 0)


if __name__ == '__main__':
    unittest.main()
