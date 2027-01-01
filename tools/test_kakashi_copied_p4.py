"""Part 4 unit tests: Kakashi copied Ulti (slot 2) & R (slot 10) for tanks 71-85.

Run from the project root:
    python -m unittest tools.test_kakashi_copied_p4 -v
"""
import pathlib
import random
import struct
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'server') not in sys.path:
    sys.path.insert(0, str(ROOT / 'server'))

from bangbang.engine.battle_runtime import BattleArena, TankActions
from bangbang.engine.combat_math import D
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks.borrowing import borrowed_e_rules, copy_rules_p4
from bangbang.gameplay.tanks.borrowing.borrowed_e import ULT_POWER, executor

P = (620, 1180)
PART4_TANKS = tuple(range(71, 86))
PART4_NO_R = frozenset((73, 78, 84))


class Part4Base(unittest.TestCase):
    def make(self, donor, slot, *, dist=150, p_hp=6000, t_hp=10**6, a_hp=9000, ally_pos=None):
        self.clock = VirtualClock()
        state = dict(
            char_id=555, name='Tester', tank_id=10000055, tank_level=1,
            room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589),
            bots=[
                dict(object_id=2, acct_id=1234, tank_id=10000000 + donor, tank_level=1, name='Foe', side='enemies'),
                dict(object_id=3, acct_id=1235, tank_id=10000019, tank_level=1, name='Ally', side='allies'),
            ],
        )
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(4))
        self.map_patch = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        self.map_patch.start()
        self.addCleanup(self.map_patch.stop)
        self.tick(3100)
        self.p = self.arena.player
        self.t = self.arena.actors[2]
        self.al = self.arena.actors[3]
        self.p.position, self.p.motion = P, None
        self.t.position, self.t.motion = (P[0] + dist, P[1]), None
        self.al.position, self.al.motion = ally_pos or (P[0] - 120, P[1]), None
        self.p.max_hp, self.p.hp = D(10000), D(p_hp)
        self.t.max_hp, self.t.hp = D(10**6), D(t_hp)
        self.al.max_hp, self.al.hp = D(10000), D(a_hp)
        self.p.passive_ready_at = 2**60
        self.p.mp = 150
        self.p.cooldowns[1] = 0
        self.t.last_skill = 10 if slot == 10 else 1
        return self.p, self.t, self.al

    def give_copy(self, donor, slot):
        now = self.clock()
        full = 10000000 + donor
        self.p.borrow_serial = 1
        s = self.p.borrow_sessions[1] = dict(
            serial=1, tank=full, slot=slot, generation=self.p.generation,
            used=False, copied_at=now - 999, cooldown=20000, form_state={},
        )
        self.p.borrowed = 1
        v = executor(self.p, 1)
        s['base_skill'] = v.native_slot(slot)[0]
        s['base_basic'] = v.native_slot(0)[0]
        return v

    def tap_copy(self):
        with patch.object(self.t, 'is_untargetable', return_value=False), \
                patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
            self.press(int(self.t.position_at(self.clock())[0]), self.t.id, slot=1)
        self.assertIsNotNone(self.p.borrowed)
        self.tick(320)
        return executor(self.p, self.p.borrowed)

    def press(self, x=P[0] + 150, tg=2, slot=1, y=P[1]):
        return self.arena.handle_for(1, 503, struct.pack('<IIBhh', self.arena.scene_id, tg, slot, x, y))

    def tick(self, ms, step=20):
        end = 0
        while end < ms:
            inc = min(step, ms - end)
            self.arena.tick(self.clock.advance(inc))
            end += inc

    def slot_id(self, slot=1):
        return struct.unpack_from('<I', self.p._cooldown(slot)[1])[0]


class RulesAndNoRTest(Part4Base):
    def test_part4_scope_and_no_r_decisions(self):
        self.assertEqual(copy_rules_p4.TANKS, PART4_TANKS)
        for tank in PART4_TANKS:
            full = 10000000 + tank
            if tank in PART4_NO_R:
                self.assertIn(full, borrowed_e_rules.NO_R, f'{tank} should stay in NO_R')
            else:
                self.assertNotIn(full, borrowed_e_rules.NO_R, f'{tank} should be copyable for R')

    def test_no_r_tanks_fall_back_to_e_on_tap(self):
        for tank in sorted(PART4_NO_R):
            with self.subTest(tank=tank):
                self.make(tank, 10)
                view = self.tap_copy()
                self.assertEqual(view._session['slot'], 1)
                self.assertEqual(view._session['tank'], 10000000 + tank)


class TankParityTest(Part4Base):
    def test_71_joker_ult_and_r(self):
        # Ulti: soul tear deals 36% true dmg per 24px moved, no passive _proc heal.
        self.make(71, 2, dist=150)
        self.give_copy(71, 2)
        true_hits = []
        real_dmg = self.p.damage
        def track(raw, now, **kw):
            if kw.get('target') is self.t and kw.get('school') == 'true':
                true_hits.append(raw)
            return real_dmg(raw, now, **kw)
        self.p.damage = track
        hp0 = self.p.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(700)
        self.t.position = (self.t.position[0] + 120, self.t.position[1])
        self.tick(200)
        self.assertGreaterEqual(len(true_hits), 4)
        self.assertEqual(self.p.hp, hp0, 'Joker passive heal must not trigger')

        # R: blink + stealth + clone explosion (144 px radius) after 2s, no passive _proc heal.
        self.make(71, 10, dist=120)
        self.give_copy(71, 10)
        hp0 = self.p.hp
        t0 = self.t.hp
        self.assertTrue(self.press(P[0] + 200, 2))
        self.assertTrue(self.p.has_buff(451403, self.clock()))
        self.assertNotEqual(self.p.position, P)
        self.tick(2200)
        self.assertLess(self.t.hp, t0, 'Joker clone must explode for 270% dmg')
        self.assertEqual(self.p.hp, hp0, 'Joker passive heal must not trigger on clone')

    def test_72_apocalypse_ult_and_r(self):
        losses = []
        for dist in (150, 400):
            self.make(72, 2, dist=dist)
            self.give_copy(72, 2)
            t0 = self.t.hp
            self.assertTrue(self.press(int(self.t.position[0]), 2))
            stunned = False
            for _ in range(75):
                self.tick(20)
                if self.t.has_buff(346303, self.clock()):
                    stunned = True
            losses.append(t0 - self.t.hp)
            self.assertTrue(stunned, f'Apocalypse ulti must stun target at dist={dist}')
            self.assertFalse(self.p.has_buff(346131, self.clock()))
            self.assertFalse(self.p.has_buff(346132, self.clock()))
        self.assertGreater(losses[1], losses[0], 'Apocalypse ulti must scale with distance')

        self.make(72, 10, dist=150)
        self.give_copy(72, 10)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(1000)
        self.assertLess(self.t.hp, t0)
        self.assertFalse(self.p.has_buff(346131, self.clock()))
        self.assertFalse(self.p.has_buff(346132, self.clock()))

    def test_73_baymax_ult_ally_shield_and_form(self):
        self.make(73, 2, dist=300, a_hp=5000)
        self.give_copy(73, 2)
        self.assertTrue(self.press(int(self.al.position[0]), 3))
        self.tick(1000)
        self.assertEqual(self.p.position_at(self.clock()), self.al.position)
        self.assertTrue(self.p.has_buff(347324, self.clock()))
        self.assertTrue(any(s.remaining > 0 for s in self.p.shields))
        self.assertTrue(any(s.remaining > 0 for s in self.al.shields))

    def test_74_diaochan_no_passive_spell_vamp_leak(self):
        for slot in (2, 10):
            with self.subTest(slot=slot):
                self.make(74, slot, dist=150)
                self.give_copy(74, slot)
                hp0, t0 = self.p.hp, self.t.hp
                self.assertTrue(self.press(int(self.t.position[0]), 2))
                self.tick(3000)
                self.assertLess(self.t.hp, t0, f'Diao Chan slot={slot} must deal damage')
                self.assertEqual(self.p.hp, hp0, f'Diao Chan passive 25% vamp leaked in slot={slot}')
                for mark in range(348111, 348115):
                    self.assertFalse(self.t.has_buff(mark, self.clock()))
                if slot == 10:
                    self.assertTrue(self.t.position_at(self.clock())[0] < P[0] + 150)

    def test_75_lubu_ult_and_r_no_passive_empower(self):
        self.make(75, 2, dist=150)
        self.give_copy(75, 2)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(100)
        self.assertTrue(self.p.is_untargetable())
        self.tick(1100)
        self.assertLess(self.t.hp, t0)
        self.assertFalse(self.p.has_buff(349111, self.clock()))
        self.assertFalse(self.p.has_buff(349112, self.clock()))
        self.assertFalse(self.p.has_buff(349113, self.clock()))
        self.assertFalse(self.p.has_buff(349114, self.clock()))

        self.make(75, 10, dist=150)
        self.give_copy(75, 10)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(600)
        self.assertLess(self.t.hp, t0)
        self.assertTrue(self.t.has_buff(349402, self.clock()))
        self.assertFalse(self.p.has_buff(349111, self.clock()))
        self.assertFalse(self.p.has_buff(349112, self.clock()))

    def test_76_kaneki_ult_cap_and_r_single_use(self):
        self.make(76, 2, dist=150, p_hp=9000)
        self.give_copy(76, 2)
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.assertTrue(self.p.has_buff(350303, self.clock()))
        hp_before = self.p.hp
        self.t.damage(D(5000), self.clock(), target=self.p, school='true')
        # 4% cap per hit, then 2% healed for being hit.
        self.assertEqual(hp_before - self.p.hp, D(400) - D(200))
        self.tick(600)
        self.assertGreater(self.p.hp, D(8500), 'Kaneki ulti regen tick')

        self.make(76, 10, dist=150, p_hp=8000)
        self.give_copy(76, 10)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(100)
        self.assertLess(self.t.hp, t0)
        self.assertIsNone(self.p.borrowed, 'Kaneki R is 1 use only')
        self.assertFalse(self.p.has_buff(350111, self.clock()))

    def test_77_zoro_ult_and_r_buffs(self):
        # Plain Space copy: small wave (200% * 0.99 + 5% missing HP true dmg), no mark, no Sat Kiem, 2 uses.
        self.make(77, 2, dist=150, t_hp=500000)
        v0 = self.give_copy(77, 2)
        v0._session.update(source=2, form={}, uses=2)
        cast_time = self.clock()
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(800)
        self.assertLess(self.t.hp, t0 - D(20000), 'Zoro ulti includes 5% missing HP true dmg')
        self.assertFalse(self.t.has_buff(351112, self.clock()))
        self.assertFalse(self.p.has_buff(351432, self.clock()))
        self.assertFalse(self.p.has_buff(351433, self.clock()))
        self.assertIsNotNone(self.p.borrowed, 'Copied Zoro Space keeps Kakashi two-use rule')

        # Kakashi still waits 75% of the donor cooldown between copies.
        self.assertEqual(self.p.borrow_sessions[self.p.borrowed]['ready_at'], cast_time + 4875)

        # Copying Dai Tram Thien when Zoro has it ready: one empowered wave, then knockup and slow.
        self.make(77, 2, dist=150, t_hp=500000)
        v = self.give_copy(77, 2)
        v._session['state']['borrowed_tam_kiem'] = True
        v._session.update(source=2, form={}, uses=2)
        self.assertEqual(self.slot_id(1), 351321)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(500)
        self.assertLess(self.t.hp, t0)
        self.assertTrue(self.t.has_buff(351312, self.clock()))
        self.assertFalse(self.t.has_buff(351112, self.clock()))
        self.assertFalse(self.p.has_buff(351432, self.clock()))

        self.assertFalse(self.t.has_buff(351303, self.clock()))
        self.tick(700)
        self.assertFalse(self.t.has_buff(351312, self.clock()))
        self.assertTrue(self.t.has_buff(351303, self.clock()))
        self.assertAlmostEqual(self.t._speed(self.clock()), int(self.t.stats['iSpeed']) * .25, delta=.5)
        self.tick(1000)
        self.assertFalse(self.t.has_buff(351303, self.clock()))

        # R copy: frontal guard blocks projectiles & reduces front damage by 60%, no Kiem Y, back unprotected.
        self.make(77, 10, dist=150)
        self.give_copy(77, 10)
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.assertTrue(self.p.has_buff(351401, self.clock()))
        self.assertFalse(self.p.has_buff(351402, self.clock()))
        self.arena.current_flight = dict(id=77, start=self.t.position, end=self.p.position, template=1)
        try:
            self.assertTrue(self.p.projectile_blocked(self.p, self.clock()))
        finally:
            self.arena.current_flight = None
        hp_front = self.p.hp
        self.t.damage(D(1000), self.clock(), target=self.p, school='physical', ignore_armor=True)
        self.assertEqual(hp_front - self.p.hp, D(400))
        # From behind: no block, full damage.
        self.t.position = (P[0] - 150, P[1])
        self.arena.current_flight = dict(id=78, start=self.t.position, end=self.p.position, template=1)
        try:
            self.assertFalse(self.p.projectile_blocked(self.p, self.clock()))
        finally:
            self.arena.current_flight = None
        hp_back = self.p.hp
        self.t.damage(D(1000), self.clock(), target=self.p, school='physical', ignore_armor=True)
        self.assertEqual(hp_back - self.p.hp, D(1000))
        self.tick(200)
        self.assertFalse(self.p.has_buff(351431, self.clock()), 'Kakashi must not gain Kiem Y')

    def test_78_mikasa_ult_no_inverse_armor_and_instant_cleanup(self):
        self.make(78, 2, dist=120)
        self.give_copy(78, 2)
        flags = []
        real_dmg = self.p.damage
        def track(raw, now, **kw):
            if kw.get('target') is self.t:
                flags.append(bool(kw.get('inverse_armor')))
            return real_dmg(raw, now, **kw)
        self.p.damage = track
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.assertEqual(flags, [False], 'Mikasa passive inverse_armor must not leak')
        self.assertTrue(self.t.has_buff(352302, self.clock()))
        self.tick(300)
        self.assertIsNone(self.p.borrowed)
        self.tick(4000)
        self.assertEqual(self.p.borrow_sessions, {})

    def test_79_thuytinh_ult_and_r(self):
        self.make(79, 2, dist=150)
        self.give_copy(79, 2)
        hp0, t0 = self.p.hp, self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(4800)
        self.assertLess(self.t.hp, t0)
        self.assertGreater(self.p.hp, hp0)

        self.make(79, 10, dist=150, t_hp=500000)
        self.give_copy(79, 10)
        self.t._buff(353205, self.clock(), self.t.id)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(100)
        self.assertLess(self.t.hp, t0 - D(50000), 'Thuy Tinh R consumes freeze for +15% missing HP energy dmg')

    def test_80_doraemon_ult_and_r_portal(self):
        self.make(80, 2, dist=150)
        self.give_copy(80, 2)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(1200)
        self.assertLess(self.t.hp, t0)
        self.assertTrue(self.t.has_buff(354303, self.clock()))

        self.make(80, 10, dist=300, a_hp=5000)
        self.give_copy(80, 10)
        self.assertTrue(self.press(P[0] + 150, 1))
        self.tick(800)
        self.al.position, self.al.motion = (P[0] + 150, P[1]), None
        self.p.position, self.p.motion = (P[0] - 200, P[1]), None
        self.tick(1600)
        self.assertGreater(self.al.hp, D(5000))
        self.assertLess(self.al.position_at(self.clock())[0], P[0])

    def test_81_swordgod_r_exact_100pct_no_passive_energy_bonus(self):
        self.make(81, 10, dist=150)
        self.give_copy(81, 10)
        with patch.object(TankActions, 'combat_stat', lambda s, k, n: D(1000)):
            dealt = []
            real_dmg = self.p.damage
            def track(raw, now, **kw):
                if kw.get('target') is self.t:
                    dealt.append(raw)
                return real_dmg(raw, now, **kw)
            self.p.damage = track
            self.p.mp = 150
            self.assertTrue(self.press(int(self.t.position[0]), 2))
            self.assertEqual(dealt, [D(1000)], 'Sword God R must deal 100%, not 125% passive scaling')
            self.assertTrue(self.p.has_buff(355403, self.clock()))

        self.make(81, 2, dist=150)
        self.give_copy(81, 2)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(1700)
        self.assertLess(self.t.hp, t0)
        self.assertTrue(self.t.has_buff(355305, self.clock()))

    def test_82_nezha_ult_form_and_r_root(self):
        self.make(82, 2, dist=150)
        self.give_copy(82, 2)
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(1300)
        self.assertEqual(self.slot_id(0), 356601)
        self.assertFalse(self.p.has_buff(356111, self.clock()))
        self.assertFalse(self.p.has_buff(356112, self.clock()))
        # Taking damage must NOT install Nezha passive 356121.
        self.t.damage(D(300), self.clock(), target=self.p, school='energy')
        self.assertFalse(self.p.has_buff(356121, self.clock()))

        self.make(82, 10, dist=150)
        self.give_copy(82, 10)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(500)
        self.assertLess(self.t.hp, t0)
        self.assertTrue(self.t.has_buff(356402, self.clock()))
        self.assertFalse(self.p.has_buff(356111, self.clock()))

    def test_83_strange_ult_and_r_no_passive_shield_or_reveal(self):
        self.make(83, 2, dist=150)
        self.give_copy(83, 2)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(1500)
        self.assertLess(self.t.hp, t0)
        self.assertFalse(self.p.has_buff(357111, self.clock()))
        self.assertFalse(self.p.has_buff(357121, self.clock()))

        self.make(83, 10, dist=150)
        self.give_copy(83, 10)
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(500)
        self.assertTrue(self.t.has_buff(357402, self.clock()))
        self.assertFalse(self.p.has_buff(357111, self.clock()))
        self.assertFalse(self.p.has_buff(357121, self.clock()))

    def test_84_zhuge_ult_wind_array(self):
        self.make(84, 2, dist=150)
        self.give_copy(84, 2)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(4000)
        self.assertLess(self.t.hp, t0)
        self.assertIsNone(self.p.borrowed)
        self.tick(4000)
        self.assertEqual(self.p.borrow_sessions, {})

    def test_85_athena_ult_death_floor_and_r_missing_hp(self):
        self.make(85, 2, dist=150, a_hp=100)
        self.give_copy(85, 2)
        self.assertTrue(self.press(int(self.al.position[0]), 3))
        self.assertTrue(self.al.has_buff(359301, self.clock()))
        self.t.damage(D(5000), self.clock(), target=self.al, school='true')
        self.assertEqual(self.al.hp, D(1))
        self.assertTrue(self.al.alive)
        self.tick(3200)
        self.assertEqual(self.al.hp, D(3001))
        self.assertFalse(self.p.has_buff(359113, self.clock()))

        self.make(85, 10, dist=200, t_hp=500000)
        self.give_copy(85, 10)
        t0 = self.t.hp
        self.assertTrue(self.press(int(self.t.position[0]), 2))
        self.tick(1400)
        self.assertLess(self.t.hp, t0 - D(70000))
        self.assertIsNone(self.p.borrowed, 'Athena R is 1 use only')
        self.assertFalse(self.p.has_buff(359113, self.clock()))


if __name__ == '__main__':
    unittest.main()
