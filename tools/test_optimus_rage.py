"""Optimus Prime rework: rage-fed slash ultimate, combo knock-up and rage economy."""
import random
import struct
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks import optimus


class OptimusRageTest(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=10000062, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=10000019, tank_level=1, name='Opponent', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player = self.arena.player
        self.player.position = (500, 540)
        self.target = self.arena.bot
        self.target.position = (600, 540)
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()  # Isolate measured damage from the map's automated turrets.
        self.addCleanup(map_tick.stop)
        self.assertIsInstance(self.player, optimus.OptimusActions)

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def cast(self, slot, x, y=540):
        request = struct.pack('<IIBhh', self.arena.scene_id, 0, slot, x, y)
        return self.arena.handle_for(self.player.id, 503, request)

    def test_base_skill_intervals_with_current_modifiers(self):
        for slot, duration in ((1, 7500), (10, 10000)):
            with self.subTest(slot=slot):
                case = type(self)()
                case.setUp()
                self.addCleanup(case.doCleanups)
                expected = case.clock() + case.player.skill_cooldown(duration, slot)
                self.assertTrue(case.cast(slot, 900))
                self.assertEqual(case.player.cooldowns[slot], expected)

    def ult(self):
        start = self.player.position_at(self.clock())
        return self.cast(2, *map(int, start))

    def add_enemy(self, ident, position):
        other = type(self.target)(self.arena, ident, dict(self.target.info, object_id=ident, acct_id=1234 + ident),
                                  self.target.camp, position)
        self.arena.actors[other.id] = other
        return other

    def test_ultimate_needs_25_rage_and_has_no_cooldown(self):
        self.player.mp = 24
        self.ult()
        self.assertEqual(self.player.mp, 24)
        self.assertEqual(self.target.hp, self.target.max_hp)
        self.player.mp = 50
        self.assertTrue(self.ult())
        self.assertEqual(self.player.mp, 25)
        self.assertEqual(self.player.cooldowns[2], self.clock() + 500, 'Space shows the 0.5 s wait after the burst')
        self.player.mp = 25                         # Ignore passive decay between casts.
        self.ult()
        self.assertEqual(self.player.mp, 25, 'a second press right away is refused')
        self.tick(optimus.ULT_GAPS_MS[0] - 100)
        self.player.mp = 25
        self.ult()
        self.assertEqual(self.player.mp, 25, 'still refused before 0.4 s')
        self.tick(100)
        self.player.mp = 25
        self.ult()
        self.assertEqual(self.player.mp, 0)
        self.assertEqual(self.player.ult_stage, 2, 'the second slash came out during Justice Knight')
        self.tick(optimus.ULT_GAPS_MS[0])
        hp = self.target.hp
        self.ult()
        self.assertEqual((self.player.mp, self.target.hp, self.player.ult_stage), (0, hp, 2),
                         'an empty rage bar locks the ultimate')

    def test_rage_does_not_decay_for_two_seconds_after_a_slash(self):
        self.target.position = (1500, 540)          # Out of range: no hit rage.
        self.player.mp = 100
        self.ult()
        self.assertEqual(self.player.mp, 75, 'the slash itself still costs 25')
        self.tick(optimus.ULT_RAGE_HOLD_MS - 100)
        self.assertEqual(self.player.mp, 75, 'no passive decay right after slashing')
        self.tick(1300)
        self.assertLess(self.player.mp, 75, 'decay resumes after the hold')

    def test_slash_effect_points_at_the_requested_destination(self):
        self.player.mp = 200
        self.ult()
        self.tick(optimus.ULT_GAPS_MS[0])
        start = self.player.position_at(self.clock())
        dest = (int(start[0]), int(start[1]) - 200)
        with patch.object(self.player, '_skill_event', wraps=self.player._skill_event) as spy:
            self.cast(2, *dest)
        skill, s, d = spy.call_args[0][:3]
        self.assertEqual((skill, tuple(d)), (819012, dest))

    def test_burst_slash_is_true_damage_heals_14_percent_on_one_tank_and_enters_justice_knight(self):
        self.player.mp = 200
        self.player.hp = Decimal(100)
        before = self.target.hp
        self.ult()
        now = self.clock()
        self.assertEqual(self.player.mp, 175)
        self.assertLess(self.target.hp, before)
        self.assertTrue(self.player.form)
        self.assertTrue(self.player.has_buff(8190312, now))
        self.assertFalse(self.player.has_buff(8190311, now), 'basic attack is never replaced by a melee swing')
        self.assertEqual(self.player.hp, 100 + self.player.max_hp * Decimal('.14'))
        # True damage ignores armour: compare against the raw falloff formula.
        power = self.player.combat_stat('iAttack', now)
        expected = power * (optimus.BURST_POWER[0] - optimus.BURST_POWER[1] * Decimal(100) / 216)
        self.assertAlmostEqual(float(before - self.target.hp), float(expected), delta=float(expected) * .35)

    def test_basic_attack_stays_a_shot_in_justice_knight(self):
        self.player.mp = 200
        self.ult()
        self.assertTrue(self.player.form)
        self.tick(2000)
        shots = []
        real = self.player.shoot
        self.player.shoot = lambda skill, *a, **k: shots.append(skill) or real(skill, *a, **k)
        self.cast(0, 1100)
        self.assertEqual(shots, [819010], 'only Space slashes; the basic attack still fires')

    def test_burst_miss_does_not_heal(self):
        self.target.position = (1200, 540)
        self.player.mp = 100
        self.player.hp = Decimal(100)
        self.ult()
        self.assertEqual(self.player.hp, 100)
        self.assertTrue(self.player.form, 'every burst slash enters Justice Knight')

    def test_sequence_heal_table_and_seven_second_reset(self):
        self.player.mp = 200
        self.ult()                                  # Burst slash.
        self.assertEqual(self.player.ult_stage, 1)
        self.tick(3000)                             # Leave the 3 s rolling heal cap window.
        self.player.mp = 200
        self.player.hp = Decimal(100)
        self.target.hp = self.target.max_hp
        self.ult()                                  # Second slash, one tank hit: 8%.
        self.assertEqual(self.player.hp, 100 + self.player.max_hp * Decimal('.08'))
        self.assertEqual(self.player.ult_stage, 2)
        self.tick(3000)
        self.add_enemy(3, (560, 600))
        self.player.hp = Decimal(100)
        self.ult()                                  # Third slash, two tanks hit: 11%.
        self.assertEqual(self.player.hp, 100 + self.player.max_hp * Decimal('.11'))
        self.assertEqual(self.player.ult_stage, 0, 'after the last slash the burst comes back')
        self.tick(optimus.ULT_GAPS_MS[2])
        self.ult()                                  # Burst again.
        self.tick(optimus.ULT_RESET_MS)
        self.assertEqual(self.player.ult_stage_at(self.clock()), 0, '7 s idle resets the sequence')

    def test_chain_waits_half_a_second_between_slashes_and_one_and_a_half_after(self):
        self.target.position = (1500, 540)          # Out of range: no hit rage.
        for stage, gap in enumerate((500, 500, 1500)):
            self.player.mp = 100
            self.ult()
            self.assertEqual(self.player.cooldowns[2], self.clock() + gap)
            self.tick(gap - 1)
            self.player.mp = 100
            self.ult()
            self.assertEqual(self.player.mp, 100, f'refused before the {gap} ms wait after slash {stage}')
            self.tick(1)
        self.assertEqual(self.player.ult_stage, 0, 'the next press is the burst again')
        self.player.mp = 100
        self.ult()
        self.assertEqual((self.player.mp, self.player.ult_stage), (75, 1))

    def test_full_space_chain_one_target_heals_thirty_percent_for_75_rage(self):
        self.player.mp = 100
        self.player.hp = Decimal(100)
        for stage, total in enumerate(('.14', '.22', '.30')):
            if stage:
                self.tick(optimus.ULT_GAPS_MS[stage - 1])
            self.target.hp = self.target.max_hp
            self.ult()
            self.assertEqual(self.player.hp, 100 + self.player.max_hp * Decimal(total))
            self.assertEqual(self.player.mp, 100 - 25 * (stage + 1))

    def test_heal_tables_scale_up_to_five_tanks(self):
        def table(heal):
            return [float(heal[min(n, len(heal) - 1)]) for n in range(8)]
        self.assertEqual(table(optimus.SLASH_HEAL), [0, .08, .11, .14, .17, .20, .20, .20])
        self.assertEqual(table(optimus.BURST_HEAL), [0, .14, .175, .21, .245, .28, .28, .28])

    def test_each_extra_target_takes_fifteen_percent_less_down_to_half(self):
        self.player.mp = 200
        self.ult()                                  # Burst first; measure a follow-up slash.
        self.tick(optimus.ULT_GAPS_MS[0])
        others = [self.add_enemy(10 + i, (500 + 20 * (i + 1), 600)) for i in range(5)]
        self.target.position = (510, 540)           # Nearest: full damage.
        victims = [self.target] + others
        for v in victims:
            v.hp = v.max_hp
        strikes = []
        real = self.player._strike
        def spy(target, power, *a, **k):
            strikes.append((target.id, power))
            return real(target, power, *a, **k)
        with patch.object(self.player, '_strike', side_effect=spy):
            self.ult()
        base = strikes[0][1]
        self.assertEqual(strikes[0][0], self.target.id, 'nearest target is hit first')
        ids = {v.id for v in victims}
        ratios = [round(float(p / base), 2) for i, p in strikes if i in ids]
        self.assertEqual(ratios, [1.0, .85, .7, .55, .5, .5])

    def test_slashes_without_targets_do_not_heal(self):
        self.target.position = (1200, 540)
        self.player.mp = 200
        self.ult()
        self.tick(optimus.ULT_GAPS_MS[0])
        self.player.hp = Decimal(100)
        self.ult()
        self.assertEqual(self.player.hp, 100)

    def record_gains(self):
        gains = []
        original = self.player._resource
        def record(delta, now=None):
            if delta > 0:
                gains.append(delta)
            return original(delta, now)
        self.player._resource = record
        return gains

    def test_skills_give_rage_only_for_enemy_tanks(self):
        self.target.position = (1500, 900)          # Tank out of reach.
        minion = self.add_enemy(9, (700, 540))
        minion.info['npc_template'] = 1             # A minion in the skill 1 strip.
        gains = self.record_gains()
        self.cast(1, 980)
        self.assertLess(minion.hp, minion.max_hp, 'the minion is still hit')
        self.assertEqual(gains, [], 'but it gives no rage')

    def test_basic_hits_give_rage_from_any_target(self):
        minion = self.add_enemy(9, (600, 540))
        minion.info['npc_template'] = 1
        self.target.position = (1500, 900)
        gains = self.record_gains()
        hit, lost = self.player._strike(minion, Decimal(100), self.clock(), basic=True)
        self.assertTrue(lost)
        self.assertEqual(gains, [optimus.BASIC_RAGE], 'a basic hit on a minion still gives rage')
        gains.clear()
        self.player._strike(self.target, Decimal(100), self.clock(), basic=True)
        self.assertEqual(gains, [optimus.BASIC_RAGE])

    def test_combo_that_hits_no_enemy_tank_gives_half_combo_rage(self):
        self.target.position = (1500, 900)          # Nothing on the strip or dash path.
        self.cast(10, 900)
        self.tick(600)
        gains = self.record_gains()
        self.cast(1, 980)                           # Dash to the sword, hits nobody.
        for _ in range(40):
            self.tick(20)
        self.assertIsNone(self.player.dash)
        self.assertEqual(gains, [optimus.COMBO_MISS_RAGE])
        self.assertEqual(optimus.COMBO_MISS_RAGE, 21)

    def test_lone_skill_misses_give_no_rage(self):
        self.target.position = (1500, 900)
        gains = self.record_gains()
        self.cast(1, 980)                           # No sword: no dash.
        self.cast(10, 300)
        self.tick(1200)
        self.assertEqual(gains, [])

    def test_skill_one_and_two_combo_knocks_up_for_1500ms_and_grants_50_rage(self):
        self.target.position = (720, 540)
        self.player.mp = 0
        self.cast(10, 900)                          # Skill 2: sword at (900, 540).
        self.tick(600)                              # Sword lands, outside the target.
        self.player.mp = 0
        gains = []
        original = self.player._resource
        def record(delta, now=None):
            if delta > 0:
                gains.append(delta)
            return original(delta, now)
        self.player._resource = record
        self.cast(1, 980)                           # Skill 1 meets the sword: dash.
        self.assertEqual(gains, [optimus.SKILL_RAGE])  # Skill 1's own strip hit.
        knocked_at = None
        for _ in range(40):
            self.tick(20)
            if knocked_at is None and self.target.has_buff(8190222, self.clock()):
                knocked_at = self.clock()
        self.assertIsNotNone(knocked_at, 'dash must knock up the target')
        self.assertEqual(gains, [optimus.SKILL_RAGE, optimus.COMBO_RAGE],
                         'the knocked-up dash hit pays +50 once instead of +25')
        start = self.target.buff_started[8190222]
        self.assertTrue(self.target.has_buff(8190222, start + 1400))
        self.assertFalse(self.target.has_buff(8190222, start + 1500))

    def test_combo_knockup_is_strongest_on_the_dash_centre_line(self):
        self.target.position = (720, 540)           # On the dash line.
        edge = self.add_enemy(self.target.id + 77, (800, 570))  # Clipped by the edge.
        self.cast(10, 900)
        self.tick(600)
        self.cast(1, 980)
        for _ in range(40):
            self.tick(20)
        for actor, ms in ((self.target, optimus.COMBO_KNOCKUP_MS), (edge, optimus.COMBO_KNOCKUP_EDGE_MS)):
            start = actor.buff_started[8190222]
            self.assertTrue(actor.has_buff(8190222, start + ms - 100))
            self.assertFalse(actor.has_buff(8190222, start + ms))

    def test_kill_and_assist_grant_50_rage(self):
        self.player.mp = 0
        self.target.hp = Decimal(1)
        self.player._hit(self.target, Decimal(100), self.clock())
        self.assertFalse(self.target.alive)
        self.assertEqual(self.player.mp, optimus.SKILL_RAGE + optimus.TAKEDOWN_RAGE)
        other = self.add_enemy(3, (560, 600))
        self.player.mp = 0
        self.player._hit(other, Decimal(10), self.clock())
        self.tick(1000)
        self.player.mp = 0
        other.damage_credit = None                  # Someone else lands the kill.
        other.commit_hp(Decimal(0), self.clock())
        self.assertFalse(other.alive)
        self.assertEqual(self.player.mp, optimus.TAKEDOWN_RAGE)
        # Outside the 5 s assist window there is no reward.
        third = self.add_enemy(4, (560, 480))
        self.player._hit(third, Decimal(10), self.clock())
        self.tick(optimus.ASSIST_WINDOW_MS + 100)
        self.player.mp = 0
        third.commit_hp(Decimal(0), self.clock())
        self.assertEqual(self.player.mp, 0)

    def test_sword_area_and_rage_damage_reduction_do_not_stack(self):
        now = self.clock()
        self.assertTrue(self.player.has_buff(8190103, now))

        def taken(mp, zone=None):
            self.player.hp = self.player.max_hp
            self.player.mp = mp
            for template in (8190421, 8190422):
                self.player.remove_buff(template, now)
            if zone:
                self.player._buff(zone, now, self.player.id, duration=550)
            self.target.damage(Decimal(1000), now, target=self.player)
            return float(self.player.max_hp - self.player.hp)

        base = taken(0)
        self.assertGreater(base, 0)
        self.assertAlmostEqual(taken(200) / base, 0.5, places=2)
        self.assertAlmostEqual(taken(0, 8190421) / base, 0.65, places=2)
        self.assertAlmostEqual(taken(0, 8190422) / base, 0.8, places=2)
        self.assertAlmostEqual(taken(200, 8190421) / base, 0.5, places=2, msg='larger reduction wins, no 75%')
        self.assertAlmostEqual(taken(40, 8190421) / base, 0.65, places=2)

    def test_rage_is_capped_at_200(self):
        self.player.mp = 190
        self.player._resource(50)
        self.assertEqual(self.player.mp, optimus.RAGE_MAX)
        self.assertEqual(optimus.RAGE_MAX // optimus.ULT_COST, 8)


if __name__ == '__main__':
    unittest.main()
