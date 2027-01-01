"""Black Panther's skill drain, Dracula's HP curve and guarded blood ritual.

Run from the project root:
    runtime\\python\\python.exe -B -X utf8 tools/test_panther_dracula.py
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / 'server')):
    if path not in sys.path:
        sys.path.insert(0, path)

from tools.test_aquaman_panda import KitBattle
from tools.test_kakashi_copied_p5 import D
from bangbang.gameplay.tanks.dracula import RITUAL_GUARD
from bangbang.gameplay.tanks.panther import SKILL_VAMP
from bangbang.gameplay.tanks.saitama import THIN_BASE_HP
from bangbang.persistence.template_repo import tank_stats

HP_CURVE = [3000, 3120, 3301, 3541, 3840, 4200]


class PantherDraculaTest(KitBattle):
    def drained(self, slot, ms, *, npc=False, copy=False):
        """Share of the enemy's lost HP that came back to the caster."""
        self.battle(100, slot, copy=copy)
        if npc:
            self.t.info['npc_template'] = 1
        self.p.hp = before = D(1000)
        if copy:
            self.assertTrue(self.cast(self.arena, self.slot, *self.spot, target=self.t.id))
        else:
            self.press()
        self.tick(ms)
        lost = self.t.max_hp - self.t.hp
        self.assertGreater(lost, 0)
        return float((self.p.hp - before) / lost)

    def test_panther_skills_drain(self):
        for slot, ms in ((1, 1500), (10, 2500), (2, 5000)):
            with self.subTest(slot=slot):
                self.assertAlmostEqual(self.drained(slot, ms), float(SKILL_VAMP), delta=.003)

    def test_panther_drains_half_from_non_tanks(self):
        self.assertAlmostEqual(self.drained(1, 1500, npc=True), float(SKILL_VAMP) / 2, delta=.003)

    def test_panther_basic_shot_does_not_drain(self):
        self.battle(100, 1)
        self.p.hp = D(1000)
        self.assertEqual(self.shoot(), 0)
        self.assertLess(self.t.hp, self.t.max_hp)

    def test_copied_panther_skills_do_not_drain(self):
        for slot, ms in ((1, 1500), (10, 2500)):
            with self.subTest(slot=slot):
                self.assertEqual(self.drained(slot, ms, copy=True), 0)

    def test_dracula_hp_curve_stays_thin(self):
        self.assertEqual([int(tank_stats(10000057, level)['iHp']) for level in range(1, 7)], HP_CURVE)
        self.assertLess(HP_CURVE[-1], THIN_BASE_HP)

    def test_dracula_bat_bites_for_85_percent(self):
        """Six bites of 85%, one every half second, after the 68% hit when the bat form starts."""
        self.battle(57, 1)
        attack = self.p.combat_stat('iAttack', self.clock())
        hits = []
        damage = self.p.damage

        def record(raw, *args, **kwargs):
            hits.append(float(raw / attack))
            return damage(raw, *args, **kwargs)

        self.p.damage = record
        self.press()
        self.tick(3600)
        self.assertEqual([round(share, 2) for share in hits if round(share, 2) == .85], [.85] * 6)
        self.assertIsNone(self.p.bat)

    def hurt(self, school, basic=False):
        before = self.p.hp
        self.t.damage(D(500), self.clock(), target=self.p, school=school, basic=basic, critical_handled=True)
        return before - self.p.hp

    def test_ritual_halves_every_kind_of_damage(self):
        for school, basic in (('physical', True), ('physical', False), ('energy', False), ('true', False)):
            with self.subTest(school=school, basic=basic):
                self.battle(57, 2)
                open_hit = self.hurt(school, basic)
                self.press()
                self.tick(300)
                self.assertTrue(self.p.ready)
                self.assertAlmostEqual(float(self.hurt(school, basic) / open_hit), 1 - float(RITUAL_GUARD), delta=.01)
                self.tick(1400)
                self.assertFalse(self.p.ready)
                self.assertAlmostEqual(float(self.hurt(school, basic) / open_hit), 1, delta=.01)

    def test_ritual_is_still_broken_by_a_stun(self):
        self.battle(57, 2)
        self.press()
        self.tick(300)
        self.t._buff(385223, self.clock(), self.p.id)
        self.assertFalse(self.p.ready)
        self.tick(1500)
        self.assertEqual(self.t.hp, self.t.max_hp)


if __name__ == '__main__':
    unittest.main()
