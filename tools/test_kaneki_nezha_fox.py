"""Kaneki's cheap skills, hooking E and feeding ultimate, Na Tra's wider landing, the Fox's softer E.

Run from the project root:
    runtime\\python\\python.exe -B -X utf8 tools/test_kaneki_nezha_fox.py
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
from bangbang.gameplay.tanks.nezha import LANDING_RADIUS


class KitTest(P5Base):
    def battle(self, donor, slot, *, copy=False, dist=150, hp=10**6):
        self.arena, self.clock, self.p, self.t, self.slot = self.make(donor, slot, copy=copy, target_hp=hp, dist=dist)
        self.arena.actors = {1: self.p, 2: self.t}
        for a in (self.p, self.t):
            a.pk_safe_until = 0
        self.arena.bot_attacks = False
        self.spot = (PLAYER[0] + dist, PLAYER[1])

    def tick(self, ms):
        """Advance while the enemy bot is kept from attacking or walking."""
        for _ in range(ms // 20):
            self.t.cooldowns = {s: 2**60 for s in self.t.cooldowns}
            if self.t.motion and self.t.motion_kind != 1:
                self.t.position, self.t.motion = self.t.position_at(self.clock()), None
            self.arena.tick(self.clock.advance(20))

    def press(self):
        self.assertTrue(self.cast(self.arena, self.slot, *self.spot, target=self.t.id))

    def test_kaneki_hit_never_costs_more_than_it_heals(self):
        for slot, ms in ((1, 600), (10, 100)):
            for share in ('1', '.6', '.2'):
                with self.subTest(slot=slot, share=share):
                    self.battle(76, slot)
                    self.p.hp = before = self.p.max_hp * D(share)
                    self.press()
                    self.tick(ms)
                    self.assertLess(self.t.hp, self.t.max_hp)
                    self.assertGreaterEqual(self.p.hp, before)

    def test_kaneki_e_drags_once_and_rests(self):
        self.battle(76, 1, dist=300)
        self.press()
        self.tick(900)
        first = math.dist(self.p.position_at(self.clock()), self.t.position_at(self.clock()))
        self.assertAlmostEqual(first, 160, delta=12)
        self.spot = self.t.position_at(self.clock())
        self.p.cooldowns[1] = 0
        self.press()
        self.tick(900)
        self.assertAlmostEqual(math.dist(self.p.position_at(self.clock()), self.t.position_at(self.clock())), first, delta=2)

    def test_kaneki_e_does_not_drag_the_immune_or_structures(self):
        for prepare in (lambda t: t.info.update(npc_template=1), lambda t: setattr(t, 'cc_immune', lambda *a, **k: True)):
            self.battle(76, 1, dist=300)
            prepare(self.t)
            self.press()
            self.tick(900)
            self.assertLess(self.t.hp, self.t.max_hp)
            self.assertEqual(self.t.position_at(self.clock()), self.spot)

    def ultimate(self, hit, every, *, copy=False, active=True):
        """HP share left after 4.8 s of equal hits, starting at 60%."""
        self.battle(76, 2, copy=copy)
        self.p.hp = self.p.max_hp * D('.6')
        if active:
            self.press()
        for _ in range(4800 // every):
            self.t.damage(self.p.max_hp * D(hit), self.clock(), target=self.p, school='true')
            self.tick(every)
        return float(self.p.hp / self.p.max_hp)

    def test_kaneki_ultimate_beats_chip_damage(self):
        # 24 hits of 2.5% would take 60% of max HP.
        self.assertLess(self.ultimate('.025', 200, active=False), .05)
        self.assertGreater(self.ultimate('.025', 200), .5)

    def test_kaneki_ultimate_caps_heavy_hits(self):
        self.battle(76, 2)
        self.p.hp = self.p.max_hp * D('.6')
        self.press()
        self.t.damage(self.p.max_hp, self.clock(), target=self.p, school='true')
        self.assertAlmostEqual(float(self.p.hp / self.p.max_hp), .6 - .04 + .02, places=3)
        # The healing rests 0.25 s; the cap does not.
        self.t.damage(self.p.max_hp, self.clock(), target=self.p, school='true')
        self.assertAlmostEqual(float(self.p.hp / self.p.max_hp), .54, places=3)

    def test_kakashi_copy_feeds_too(self):
        self.assertGreater(self.ultimate('.025', 200, copy=True), .5)

    def test_nezha_lands_on_the_wider_circle(self):
        self.assertEqual(LANDING_RADIUS, 288)
        for dist, hit in ((280, True), (300, False)):
            self.battle(82, 2)
            self.press()
            self.t.position, self.t.motion = (self.spot[0] + dist, self.spot[1]), None
            self.tick(1300)
            self.assertEqual(self.t.hp < self.t.max_hp, hit, dist)
            self.assertEqual(self.p.form['count'], int(hit))

    def test_client_circle_matches_the_landing(self):
        text = (ROOT / 'client/dist/bundles/ui_asset_registry-934f8b9bc9f2.js').read_text('utf-8')
        self.assertIn(f'[356314, 485314, 486314], "", {{nCampRadius: {LANDING_RADIUS},', text)

    def test_fox_fire_heals_each_hit_even_when_damage_decays(self):
        self.battle(86, 10)
        flight = dict(template=360601, context=dict(counts={}), power=D(100),
                      source_generation=self.p.generation)
        for _ in range(2):
            before = self.p.hp
            self.p.on_bullet_hit(flight, self.t, self.clock())
            self.assertEqual(self.p.hp - before, D(55))

    def test_fox_e_waves(self):
        self.battle(86, 1, dist=60)
        self.t.stats = dict(self.t.stats, iEgArmor='0')
        raws = []
        real = self.p.damage
        self.p.damage = lambda raw, now, **k: raws.append(raw) or real(raw, now, **k)
        power = self.p.combat_stat('iEgAtk', self.clock())
        self.press()
        self.tick(900)
        self.assertEqual([round(float(r / power), 3) for r in raws[:3]], [1.5, .975, .634])


if __name__ == '__main__':
    unittest.main()
