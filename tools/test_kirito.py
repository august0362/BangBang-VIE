"""Kirito's side blades may stun the enemies around him; the centre shot never does.

Run from the project root:
    runtime\\python\\python.exe -B -X utf8 tools/test_kirito.py
"""
import math
import pathlib
import random
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / 'server')):
    if path not in sys.path:
        sys.path.insert(0, path)

from tools.test_kakashi_copied_p5 import P5Base, PLAYER

STUN, SIDE, FRONT = 371232, 72, 0


class BladeStunTest(P5Base):
    def battle(self, angle, *, dist=120, roll=0.0, empowered=True):
        """A basic attack aimed along x, with the enemy standing at `angle` degrees from it."""
        self.arena, self.clock, self.p, self.t, _ = self.make(96, 0, copy=False, dist=dist)
        self.arena.actors = {1: self.p, 2: self.t}
        for actor in (self.p, self.t):
            actor.pk_safe_until = 0
        self.arena.bot_attacks = False
        self.rolls = 0

        def random_roll():
            self.rolls += 1
            return roll
        self.arena.rng.random = random_roll
        a = math.radians(angle)
        self.t.position = (round(PLAYER[0] + dist * math.cos(a)), round(PLAYER[1] + dist * math.sin(a)))
        if empowered:
            self.p._empower(self.clock())

    def swing(self):
        """Attack, then return the stun length the enemy got when hit (None when it was not stunned)."""
        hp = self.t.hp
        self.assertTrue(self.cast(self.arena, 0, PLAYER[0] + 300))
        for _ in range(40):
            self.t.cooldowns = {s: 2**60 for s in self.t.cooldowns}
            self.arena.tick(self.clock.advance(20))
            if self.t.hp < hp:
                break
        self.assertLess(self.t.hp, hp)
        if not self.t.has_buff(STUN, self.clock()):
            return None
        return self.arena.active_buffs[(self.t.id, STUN)][1] - self.t.buff_started[STUN]

    def test_side_blade_stuns_half_of_the_time(self):
        for angle in (-144, -72, 72, 144):
            for roll, stunned in ((.49, True), (.5, False)):
                with self.subTest(angle=angle, roll=roll):
                    self.battle(angle, roll=roll)
                    self.assertEqual(self.swing() is not None, stunned)

    def test_stun_lasts_three_quarters_of_a_second(self):
        self.battle(SIDE)
        self.assertEqual(self.swing(), 750)
        self.step(self.arena, self.clock, 800)
        self.assertFalse(self.t.has_buff(STUN, self.clock()))

    def test_centre_shot_and_plain_attack_never_stun(self):
        for empowered in (True, False):
            with self.subTest(empowered=empowered):
                self.battle(FRONT, empowered=empowered)
                self.assertIsNone(self.swing())

    def test_two_blades_of_one_attack_roll_once(self):
        self.battle(SIDE, roll=.9)
        flight = dict(template=371131, context=dict(rolled=set()))
        before = self.rolls
        for _ in range(2):
            self.assertEqual(self.p._blade_stun(flight, self.t, self.clock()), [])
        self.assertEqual(self.rolls - before, 1)

    def test_longer_wall_stun_is_kept(self):
        self.battle(SIDE)
        self.p._buff(STUN, self.clock(), self.t.id)
        end = self.arena.active_buffs[(self.t.id, STUN)][1]
        self.assertIsNotNone(self.swing())
        self.assertEqual(self.arena.active_buffs[(self.t.id, STUN)][1], end)

    def test_immune_enemy_is_not_stunned(self):
        self.battle(SIDE)
        self.t.cc_immune = lambda *a, **k: True
        self.assertIsNone(self.swing())

    def test_real_chance_is_near_half(self):
        self.battle(SIDE)
        self.arena.rng.random = random.Random(7).random
        hits = 0
        for _ in range(2000):
            self.arena.active_buffs.pop((self.t.id, STUN), None)
            hits += bool(self.p._blade_stun(dict(context=dict(rolled=set())), self.t, self.clock()))
        self.assertAlmostEqual(hits / 2000, .5, delta=.04)


if __name__ == '__main__':
    unittest.main()
