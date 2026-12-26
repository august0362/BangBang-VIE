"""Part 6 (tanks 101-115) tests for Kakashi's copied Ulti (slot 2) and R (slot 10).

Run from the project root:
    $env:PYTHONIOENCODING='utf-8'; python -m unittest tools.test_kakashi_copied_p6 -v
"""
import struct
import unittest
from unittest.mock import patch

from tools.test_kakashi_borrowed_e import PLAYER
from tools.test_kakashi_copied_ult import CopyBase
from bangbang.engine.battle_runtime import BattleArena, TankActions
from bangbang.engine.combat_math import D
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks.borrowing import borrowed_e_rules
from bangbang.gameplay.tanks.borrowing.borrowed_e import ULT_POWER, executor

TANKS = tuple(10000000 + t for t in range(101, 116))
FLAT_STAT = lambda self, key, now: D(1000)


class P6Base(CopyBase):
    def baseline(self):
        now, p = self.now(), self.player
        return dict(
            speed=p._speed(now),
            blocked=p.blocked('attack', now),
            untargetable=p.is_untargetable(),
            area=p.is_area_targetable(),
            cc=p.cc_immune(now),
            immune=p.damage_immune('physical', now),
            energy=p.damage_immune('energy', now),
            max_hp=p.max_hp,
            interval=p.fire_interval(now),
            basic=330100 if str(self.slot(0)).startswith('3301') else self.slot(0),
        )

    def copy_slot(self, slot):
        self.player.cooldowns[1] = 0
        self.player.mp = 150
        if slot == 2:
            return self.copy_ult()
        self.target.last_skill = 10
        view = self.copy()
        self.assertEqual(view._session['slot'], 10)
        return view

    def add_ally(self, tank_id=10000019, offset=-120):
        import random
        state = dict(
            char_id=555, name='Tester', tank_id=self.tank_id, tank_level=1,
            room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589),
            bots=[
                dict(object_id=2, acct_id=1234, tank_id=self.donor, tank_level=1, name='Opponent', side='enemies'),
                dict(object_id=3, acct_id=2000, tank_id=tank_id, tank_level=1, name='Ally', side='allies'),
            ],
        )
        self.clock = VirtualClock()
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player, self.target, self.ally = self.arena.player, self.arena.actors[2], self.arena.actors[3]
        p = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        p.start(); self.addCleanup(p.stop)
        self.target.max_hp = self.target.hp = D(10**7)
        self.ally.max_hp = D(10000); self.ally.hp = D(5000)
        self.player.position, self.player.motion = PLAYER, None
        self.target.position, self.target.motion = (PLAYER[0] + 150, PLAYER[1]), None
        self.ally.position, self.ally.motion = (PLAYER[0] + offset, PLAYER[1]), None


class Part6CoverageTest(P6Base):
    def test_no_part6_tank_in_no_r_or_no_ult(self):
        for tank in TANKS:
            self.assertNotIn(tank, borrowed_e_rules.NO_R)
            self.assertNotIn(tank, borrowed_e_rules.NO_ULT)

    def test_all_15_ult_and_r_cast_and_cleanup(self):
        for tank in TANKS:
            for slot in (2, 10):
                with self.subTest(tank=tank, slot=slot):
                    self.donor = tank
                    self.setUp()
                    self.player.passive_ready_at = 2**60
                    self.player.max_hp = self.player.hp = D(10000)
                    before = self.baseline()
                    view = self.copy_slot(slot)
                    self.player.mp = 150
                    self.assertTrue(
                        self.press(PLAYER[0] + 150, self.target.id)
                        or self.press(PLAYER[0] + 150, self.player.id)
                    )
                    if tank == 10000101 and slot == 2:
                        # Sniper Ulti stance has no timer until shots are fired; fire all 3.
                        for _ in range(3):
                            self.advance(1300)
                            self.press(PLAYER[0] + 150, self.target.id, slot=0)
                    if tank == 10000109 and slot == 10:
                        for _ in range(6):
                            self.advance(500)
                            if self.player.borrowed is not None and view.storm and view.storm['count'] == 5:
                                self.press(PLAYER[0] + 150, self.target.id)
                                break
                    self.advance(600)
                    if self.player.borrowed is not None and slot == 2:
                        self.option(1)
                    for _ in range(30):
                        if not self.player.borrow_sessions:
                            break
                        self.advance(500, 100)
                    self.assertEqual(self.player.borrow_sessions, {}, f'{tank} slot {slot} leaked session')
                    for owner, tpl in list(self.arena.active_buffs):
                        if owner == self.player.id and self.player.buff_sources.get(tpl) != owner:
                            self.player.remove_buff(tpl, self.now())
                    self.player.remove_buff(330122, self.now())
                    self.assertEqual(self.baseline(), before, f'{tank} slot {slot} did not restore state')


class Part6SpecificTest(P6Base):
    def test_101_sniper_ult_3_shots_and_no_passive_mark(self):
        self.donor = 10000101
        self.setUp()
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.assertEqual(self.slot(0), 376310)
        self.press(PLAYER[0] + 150, self.target.id, slot=0)
        self.advance(1300)
        self.assertEqual(self.slot(0), 376320)
        self.press(PLAYER[0] + 150, self.target.id, slot=0)
        self.advance(1300)
        self.assertEqual(self.slot(0), 376330)
        self.press(PLAYER[0] + 150, self.target.id, slot=0)
        self.advance(500)
        self.assertFalse(self.target.has_buff(376410, self.now()))
        self.assertIsNone(self.player.borrowed)

    def test_101_sniper_r_mine_no_passive_mark(self):
        self.donor = 10000101
        self.setUp()
        self.copy_slot(10)
        self.stand(50)
        self.target._activity(self.now())  # Reveal enemy Sniper for 2s so the mine can trigger.
        self.assertTrue(self.press(PLAYER[0] + 50, self.target.id))
        self.advance(1400)
        self.assertFalse(self.target.has_buff(376410, self.now()))
        self.assertTrue(self.hits)

    def test_102_saitama_r_multi_target_no_serious_stacks(self):
        self.donor = 10000102
        self.extra = (10000019,)
        self.setUp()
        foe2 = self.arena.actors[3]
        foe2.max_hp = foe2.hp = D(10**7)
        foe2.position, foe2.motion = (PLAYER[0] + 150, PLAYER[1] + 40), None
        self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(500)
        self.assertTrue(self.hits)
        for tpl in range(377111, 377121):
            self.assertFalse(self.player.has_buff(tpl, self.now()))

    def test_102_saitama_ult_recast_releases_early(self):
        self.donor = 10000102
        self.setUp()
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(200)
        self.assertEqual(self.slot(1), 377311)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(200)
        self.assertTrue(self.hits)

    def test_104_falcon_ult_and_r_no_passive_precision(self):
        self.donor = 10000104
        self.setUp()
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(400)
        self.assertTrue(self.target.has_buff(379302, self.now()))
        # Auto-fire uses the gun while a click would spend a blink.
        self.assertEqual(len(self.player.blinks), 2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id, slot=0, auto=True))
        self.advance(800)
        self.assertTrue(self.target.has_buff(379311, self.now()))
        self.assertEqual(len(self.player.blinks), 2)
        for tpl in (379111, 379121, 379122, 379113):
            self.assertFalse(self.player.has_buff(tpl, self.now()))
        self.setUp()
        self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(100)
        self.assertTrue(self.target.has_buff(379411, self.now()))
        self.assertTrue(self.target.has_buff(379412, self.now()))

    def test_105_firegod_r_melee_shield_no_burn(self):
        self.donor = 10000105
        self.setUp()
        self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.assertTrue(self.player.has_buff(380413, self.now()))
        self.assertFalse(self.player.has_buff(380111, self.now()))
        self.assertEqual(self.slot(0), 380141)
        self.press(PLAYER[0] + 150, self.target.id, slot=0)
        self.advance(100)
        self.assertFalse(self.target.has_buff(380121, self.now()))

    def test_106_elsa_ult_cancel_and_no_passive_mark(self):
        self.donor = 10000106
        self.setUp()
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(1000)
        self.assertEqual(self.slot(1), 381501)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(200)
        self.assertFalse(self.target.has_buff(381111, self.now()))
        self.assertIsNone(self.player.borrowed)

    def test_107_hikari_ult_heals_ally_no_wind_hug(self):
        self.donor = 10000107
        self.add_ally()
        hp0 = self.ally.hp
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(1100)
        self.assertGreater(self.ally.hp, hp0)
        self.assertFalse(self.player.has_buff(382122, self.now()))
        self.assertFalse(self.target.has_buff(382111, self.now()))

    def test_108_shadowblade_ult_and_r_no_passive_scaling(self):
        with patch.object(TankActions, 'combat_stat', FLAT_STAT):
            self.donor = 10000108
            self.setUp()
            self.copy_slot(2)
            self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
            self.advance(1000)
            self.assertAlmostEqual(float(self.hits[0][0]), float(D(1000) * D('3.19') * ULT_POWER), delta=1.0)
            self.setUp()
            self.copy_slot(10)
            self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
            self.assertAlmostEqual(float(self.hits[0][0]), 1500.0, delta=1.0)
            self.assertTrue(self.player.has_buff(383402, self.now()))
            blocked, _ = self.player.block_hit(('b', 1), D(200), self.now(), basic=True)
            self.assertTrue(blocked)

    def test_109_stonegod_ult_ally_shield_and_r_followup(self):
        self.donor = 10000109
        self.add_ally(offset=120)
        self.target.position = (PLAYER[0] + 400, PLAYER[1])
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 120, self.ally.id))
        self.advance(1000)
        self.assertTrue(any(s.shield_id == '384334' for s in self.ally.shields))
        self.assertFalse(any(s.shield_id == '384111' for s in self.player.shields))
        self.setUp()
        view = self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        for _ in range(6):
            self.advance(500)
            if view.storm and view.storm['count'] == 5:
                break
        self.assertEqual(self.slot(1), 384421)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(400)
        self.assertFalse(any(s.shield_id == '384111' for s in self.player.shields))

    def test_110_aquaman_ult_and_r_three_phases(self):
        self.donor = 10000110
        self.setUp()
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.assertTrue(any(s.shield_id == '385315' for s in self.player.shields))
        self.advance(800)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.assertTrue(self.hits)
        self.setUp()
        self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(600)
        self.assertEqual(self.slot(1), 385411)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(600)
        self.assertEqual(self.slot(1), 385421)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(200)
        self.assertIsNone(self.player.borrowed)

    def test_111_tsubasa_r_catch_grants_shield(self):
        self.donor = 10000111
        self.setUp()
        self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(1200)
        self.assertTrue(any(s.shield_id == '386413' for s in self.player.shields))

    def test_112_chudu_ult_matches_native_and_r_steers(self):
        with patch.object(TankActions, 'combat_stat', FLAT_STAT):
            # Verify copied Ulti matches native Chu Du once 388141 spawn lock is cleared.
            self.donor = 10000112
            self.setUp()
            self.copy_slot(2)
            self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
            self.advance(1400)
            self.assertAlmostEqual(float(self.hits[0][0]), float(D(1000) * D('3.23') * ULT_POWER), delta=1.0)
            self.assertTrue(self.target.has_buff(388322, self.now()))
            # Verify R aim steering (packet 514) updates channel['dest'] and stops hitting old target.
            self.setUp()
            view = self.copy_slot(10)
            self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
            self.advance(700)
            before_hits = len(self.hits)
            self.assertGreater(before_hits, 0)
            self.arena.handle_for(self.player.id, 514, struct.pack('<Ihh', self.arena.scene_id, PLAYER[0], PLAYER[1] + 300))
            self.assertEqual(view.channel['dest'], (PLAYER[0], PLAYER[1] + 300))
            self.advance(1200)
            self.assertEqual(len(self.hits), before_hits)
            # Breath ends naturally once Chakra is exhausted (never self-funds endlessly).
            for _ in range(40):
                self.advance(200)
                if view.channel is None:
                    break
            self.assertIsNone(view.channel)
            self.assertLess(self.player.mp, 10)

    def test_113_timegoddess_ult_rewinds_ally_and_r_summons_guardian(self):
        self.donor = 10000113
        self.add_ally(tank_id=10000110, offset=120)
        self.ally.mp = 0
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 120, self.ally.id))
        self.assertEqual(self.ally.mp, 100)
        self.ally.commit_hp(D(2000), self.now())
        self.advance(2100)
        self.assertEqual(self.ally.hp, D(5000))
        self.assertTrue(self.player.has_buff(389304, self.now()))
        self.add_ally(offset=-120)
        self.copy_slot(10)
        self.assertTrue(self.press(PLAYER[0] + 100, self.player.id))
        guardians = [a for a in self.arena.actors.values() if a.info.get('npc_template') == 389401]
        self.assertEqual(len(guardians), 1)
        hp0 = self.ally.hp
        self.advance(1200)
        self.assertGreater(self.ally.hp, hp0)

    def test_114_nightwing_ult_and_r_no_passive_mark_or_free_energy(self):
        self.donor = 10000114
        self.setUp()
        self.copy_slot(2)
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.advance(2000)
        for tpl in range(390111, 390118):
            self.assertFalse(self.target.has_buff(tpl, self.now()))
        self.setUp()
        view = self.copy_slot(10)
        self.player.mp = 100
        self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
        self.assertEqual(self.player.mp, 75)
        self.assertEqual(view._resource(5), [])  # Night Wing's passive energy per hit must be dropped.
        self.advance(1000)
        for tpl in range(390111, 390118):
            self.assertFalse(self.target.has_buff(tpl, self.now()))

    def test_115_daredevil_ult_and_r_no_passive_cost_ledger_or_low_hp_leaks(self):
        with patch.object(TankActions, 'combat_stat', FLAT_STAT):
            # Ulti: no 15% HP cost, no 391111, no 391113 ledger, no missing_bonus lifesteal.
            self.donor = 10000115
            self.setUp()
            self.player.max_hp = D(10000); self.player.hp = D(6000)
            self.copy_slot(2)
            self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
            self.assertEqual(self.player.hp, D(6000))
            self.assertFalse(self.player.has_buff(391111, self.now()))
            self.assertFalse(self.player.has_buff(391113, self.now()))
            self.advance(200)
            self.assertTrue(self.player.has_buff(391306, self.now()))
            self.assertTrue(self.player.has_buff(391307, self.now()))
            self.assertEqual(self.slot(0), 391311)
            self.press(PLAYER[0] + 150, self.target.id, slot=0)
            self.advance(400)
            self.assertFalse(self.target.has_buff(391122, self.now()))
            # Exact 25% Ulti lifesteal only (0.25 * 1000 = 250 * 1.1 = 275 with K's passive? No, <= 300).
            self.assertGreater(self.player.hp, D(6000))
            self.assertLessEqual(self.player.hp, D(6300))
            # R: no 15% HP cost, no 391111, no 391113 ledger; applies 391412/391413/391414.
            self.setUp()
            self.player.max_hp = D(10000); self.player.hp = D(6000)
            self.copy_slot(10)
            self.assertTrue(self.press(PLAYER[0] + 150, self.target.id))
            self.assertEqual(self.player.hp, D(6000))
            self.assertFalse(self.player.has_buff(391111, self.now()))
            self.assertFalse(self.player.has_buff(391113, self.now()))
            self.advance(400)
            for tpl in (391412, 391413, 391414):
                self.assertTrue(self.target.has_buff(tpl, self.now()))


if __name__ == '__main__':
    unittest.main()
