"""Aquaman's energy, skill-charged current and quicker whirlpool; Panda's missing-HP healing.

Run from the project root:
    runtime\\python\\python.exe -B -X utf8 tools/test_aquaman_panda.py
"""
import math
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / 'server')):
    if path not in sys.path:
        sys.path.insert(0, path)

from tools.test_kakashi_copied_p5 import D, P5Base, PLAYER

CURRENT, STUN = 385121, 385223


class KitBattle(P5Base):
    """One tank against one idle enemy; shared with the other kit tests."""

    def battle(self, donor, slot, *, copy=False, dist=150):
        self.arena, self.clock, self.p, self.t, self.slot = self.make(donor, slot, copy=copy, dist=dist)
        self.arena.actors = {1: self.p, 2: self.t}
        for a in (self.p, self.t):
            a.pk_safe_until = 0
        self.arena.bot_attacks = False
        self.spot = (PLAYER[0] + dist, PLAYER[1])
        if donor == 110:
            self.p.mp = 100

    def tick(self, ms):
        """Advance while the enemy bot is kept from attacking or walking; return what was sent."""
        packets = []
        for _ in range(ms // 20):
            self.t.cooldowns = {s: 2**60 for s in self.t.cooldowns}
            if self.t.motion and self.t.motion_kind != 1:
                self.t.position, self.t.motion = self.t.position_at(self.clock()), None
            packets += self.arena.tick(self.clock.advance(20))
        return packets

    def press(self, slot=None):
        slot = self.slot if slot is None else slot
        self.p.cooldowns[slot] = 0
        self.assertTrue(self.cast(self.arena, slot, *self.spot, target=self.t.id))

    def shoot(self):
        """Fire one basic shot; return the healed HP."""
        before = self.p.hp
        self.press(0)
        self.tick(500)
        return self.p.hp - before


class AquamanPandaTest(KitBattle):
    # Aquaman
    def test_energy_returns_ten_every_three_seconds(self):
        self.battle(110, 1)
        self.p.mp = 0
        self.tick(6000)
        self.assertEqual(self.p.mp, 20)

    def test_third_shot_heals_and_feeds_more(self):
        self.battle(110, 1)
        self.p.hp = self.p.max_hp / 2
        gains, real = [], self.p._resource
        self.p._resource = lambda delta: (gains.append(delta) if delta else None, real(delta))[1]
        healed = []
        for _ in range(3):
            before = self.p.hp
            self.shoot()
            healed.append(float((self.p.hp - before) / self.p.max_hp))
        self.assertEqual(healed[:2], [0, 0])
        self.assertAlmostEqual(healed[2], .03 + .5 * .05, delta=.0005)
        self.assertEqual(gains, [5, 5, 10])

    def test_every_skill_readies_the_current(self):
        for slot, wait in ((1, 1500), (2, 3200), (10, 400)):
            with self.subTest(slot=slot):
                self.battle(110, slot)
                self.assertEqual(self.p._skill(0), 385100)
                self.press()
                self.assertEqual(self.p._skill(0), 385111)
                self.assertTrue(self.p.has_buff(CURRENT, self.clock()))
                self.tick(wait)
                self.spot = self.t.position_at(self.clock())
                self.press(0)
                self.assertEqual(self.p._skill(0), 385100)
                self.assertFalse(self.p.has_buff(CURRENT, self.clock()))

    def test_whirlpool_pulls_six_tenths_after_landing(self):
        self.battle(110, 1, dist=480)
        self.press()
        while self.p.dash:
            self.tick(20)
        self.tick(540)
        self.assertFalse(self.t.has_buff(STUN, self.clock()))
        self.tick(100)
        self.assertTrue(self.t.has_buff(STUN, self.clock()))

    def test_whirlpool_catches_a_tank_walking_out(self):
        """Six tenths of a second at tank speed (160) is less than the 168 radius."""
        from bangbang.gameplay.tanks.aquaman import WHIRL_DELAY
        self.assertLess(160 * WHIRL_DELAY / 1000, 168 * .6)

    def test_copied_skills_leave_kakashi_basic_alone(self):
        for slot in (1, 2, 10):
            with self.subTest(slot=slot):
                self.battle(110, slot, copy=True)
                self.assertTrue(self.cast(self.arena, self.slot, *self.spot, target=self.t.id))
                self.tick(1200)
                self.assertFalse(self.p.has_buff(CURRENT, self.clock()))

    # Panda
    def test_panda_shot_heals_by_missing_hp(self):
        for share, npc, want in (('.5', 0, .025), ('.2', 0, .034), ('.5', 1, .0125)):
            with self.subTest(share=share, npc=npc):
                self.battle(3, 1)
                if npc:
                    self.t.info['npc_template'] = 1
                self.p.hp = self.p.max_hp * D(share)
                self.assertAlmostEqual(float(self.shoot() / self.p.max_hp), want, delta=.0005)

    def test_panda_shot_never_overheals(self):
        self.battle(3, 1)
        self.p.hp = self.p.max_hp
        self.shoot()
        self.assertEqual(self.p.hp, self.p.max_hp)


if __name__ == '__main__':
    unittest.main()
