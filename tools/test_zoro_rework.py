"""Unit tests for the Zoro (10000077) rework.

Run from the project root:
    python -B -X utf8 -m unittest tools.test_zoro_rework -v
"""
import math
import random
import struct
import unittest

from tools.test_kakashi_copied_p5 import BattleArena, PLAYER, VirtualClock, _bot
from bangbang.ai.legacy.tanks import bot_ai05
from bangbang.engine.combat_math import D
from bangbang.gameplay.modifiers import skin_effects
from bangbang.gameplay.tanks import zoro
from bangbang.persistence.battle_persistence import dump_arena, restore_arena, resume_packets

X, Y = PLAYER


class ZoroReworkBase(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        self.arena = BattleArena(dict(
            char_id=555, name='T', tank_id=10000077, tank_level=1,
            room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589),
            bots=[_bot(10000019, 2), _bot(10000019, 3)]), clock=self.clock, rng=random.Random(7))
        self.arena.tick(self.clock.advance(3100))
        self.p = self.arena.player
        self.foe = self.arena.actors[2]
        self.foe2 = self.arena.actors[3]
        self.arena.actors = {self.p.id: self.p, self.foe.id: self.foe, self.foe2.id: self.foe2}
        for actor in (self.p, self.foe, self.foe2):
            actor.motion = None
            actor.max_hp = actor.hp = D(10**7)
        self.p.position = (X, Y)
        self.foe.position = (X + 100, Y)
        self.foe2.position = (X + 180, Y)
        self.log = []
        real_damage = self.p.damage

        def record(raw, now, **kw):
            target = kw.get('target') or self.p.enemy
            self.log.append((
                target.id,
                raw / self.p.combat_stat('iAttack', now),
                kw.get('school', 'physical'),
                bool(kw.get('basic', False)),
                bool(kw.get('no_proc', False)),
            ))
            return real_damage(raw, now, **kw)
        self.p.damage = record

    def run_ms(self, ms):
        for _ in range(ms // 20):
            self.arena.tick(self.clock.advance(20))

    def cast(self, slot, dx=100, dy=0):
        start = self.p.position_at(self.clock())
        return self.p.cast(slot, start, (start[0] + dx, start[1] + dy), 0, self.clock())

    def strike(self, attacker=None, raw=1000, **kw):
        attacker = attacker or self.foe
        before = self.p.hp
        attacker.damage(D(raw), self.clock(), target=self.p, school='true', **kw)
        return before - self.p.hp

    def bullet(self, start, end=None, attack_key=None, template=1, reflected=False):
        flight = dict(
            id=99, start=start, end=end or self.p.position_at(self.clock()),
            template=template, attack_key=attack_key, reflected=reflected,
        )
        self.arena.current_flight = flight
        try:
            return self.foe.projectile_blocked(self.p, self.clock())
        finally:
            self.arena.current_flight = None


class KiemYAndSpaceTest(ZoroReworkBase):
    def test_space_slows_by_75_percent_for_a_full_second_without_fading(self):
        base = self.foe._speed(self.clock())
        self.assertTrue(self.cast(2))
        self.run_ms(120)
        start = self.foe.buff_started[zoro.SPACE_SLOW_BUFF]
        for elapsed in (0, 400, 800, 999):
            self.assertAlmostEqual(self.foe._speed(start + elapsed), base * .25, delta=.5)
        self.run_ms(960)
        self.assertFalse(self.foe.has_buff(zoro.SPACE_SLOW_BUFF, self.clock()))
        self.assertEqual(self.foe._speed(self.clock()), base)

    def test_zoro_slow_is_the_only_exception_to_the_usual_speed_floor(self):
        now = self.clock()
        base = self.p._speed(now)
        self.assertAlmostEqual(self.p.clamp_movement_speed(1), base * .30, delta=.5)
        self.foe._buff(zoro.SPACE_SLOW_BUFF, now, self.p.id)
        self.assertAlmostEqual(self.p._speed(now), base * .25, delta=.5)
        self.p.remove_buff(zoro.SPACE_SLOW_BUFF, now)
        self.assertAlmostEqual(self.p.clamp_movement_speed(1), base * .30, delta=.5)

    def test_space_width_matches_glowing_edges(self):
        self.foe.position = (X + 240, Y + 64)
        self.foe2.position = (X + 270, Y - 65)
        self.assertTrue(self.cast(2))
        self.run_ms(660)
        self.assertEqual([(r[0], r[1]) for r in self.log if r[2] == 'physical'],
                         [(self.foe.id, D('1.0'))])
        self.assertTrue(self.foe.has_buff(zoro.SPACE_SLOW_BUFF, self.clock()))
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 1)

    def test_space_max_edge_is_128_each_side_even_on_a_leftward_shot(self):
        self.p._add_kiem_y(20, self.clock())
        self.foe.position = (X - 220, Y + 129)
        self.foe2.position = (X - 300, Y - 64)
        self.assertTrue(self.cast(2, -100))
        self.run_ms(1000)
        self.assertEqual([(r[0], r[1]) for r in self.log if r[2] == 'physical'],
                         [(self.foe2.id, D('3.4'))])

    def test_space_mid_size_scales_width_but_not_length(self):
        self.p._add_kiem_y(10, self.clock())  # size 1.5, reach 630, half-width 96
        self.foe.position = (X - 96, Y + 220)
        self.foe2.position = (X, Y + 685)  # beyond the existing 54 px forward contact
        self.assertTrue(self.cast(2, 0, 100))
        self.run_ms(860)
        self.assertEqual([(r[0], r[1]) for r in self.log if r[2] == 'physical'],
                         [(self.foe.id, D('1.5'))])

    def test_space_per_target_uses_scaled_width_and_keeps_missing_hp_separate(self):
        self.p._add_kiem_y(20, self.clock())
        self.foe.position = (X + 130, Y - 128)
        self.foe2.position = (X + 300, Y)
        for target in (self.foe, self.foe2):
            target.hp -= self.p.combat_stat('iAttack', self.clock())
        self.assertTrue(self.cast(2))
        self.run_ms(600)
        self.assertEqual([(r[0], r[1], r[2]) for r in self.log if not r[4]], [
            (self.foe.id, D('2'), 'physical'), (self.foe.id, D('.05'), 'true'),
            (self.foe2.id, D('4.8'), 'physical'), (self.foe2.id, D('.05'), 'true')])


    def test_interpolation_at_0_3_6_20(self):
        self.assertEqual(self.p.space_stats(0, 0), (D('1.0'), D('2.00'), D('480')))
        self.assertEqual(self.p.space_stats(1, 0), (D('1.3'), D('2.60'), D('570')))
        self.assertEqual(self.p.space_stats(2, 0), (D('1.6'), D('3.22'), D('660')))
        self.assertEqual(self.p.space_stats(0, 20), (D('2.0'), D('4.00'), D('780')))
        self.assertEqual(self.p.space_stats(1, 20), (D('2.0'), D('4.00'), D('780')))
        self.assertEqual(self.p.space_stats(2, 20), (D('2.0'), D('4.00'), D('780')))
        # Midpoint check (10 stacks)
        size, ratio, reach = self.p.space_stats(0, 10)
        self.assertEqual(size, D('1.5'))
        self.assertEqual(ratio, D('3.00'))
        self.assertEqual(reach, D('630'))

    def test_crossing_3_and_6_grants_charge_immediately_and_decay_keeps_held_charge(self):
        self.assertEqual(self.p.space_charges, [True, False, False])
        self.p._add_kiem_y(3, self.clock())
        self.assertEqual(self.p.space_charges, [True, True, False])
        self.p._add_kiem_y(3, self.clock())
        self.assertEqual(self.p.space_charges, [True, True, True])
        # Use smallest charge (tier 0) while at 6 stacks -> recharge starts
        self.assertTrue(self.cast(2, 200))
        self.assertEqual(self.p.space_charges, [False, True, True])
        self.assertGreater(self.p.space_next_charge, self.clock())
        # The next stored slash can be spent immediately.
        self.assertTrue(self.cast(2, 200))
        self.assertEqual(self.p.space_charges, [False, False, True])
        # Drop below 3: held tier 2 charge stays usable, recharge stops because tier 0 is unlocked
        # Wait: tier 0 is ALWAYS unlocked, so test spending only tier 1 & 2 instead.
        self.p.space_charges = [True, False, True]
        self.p.kiem_y = 2
        self.p.active_buffs[(self.p.id, zoro.KIEM_Y_BUFF)] = (self.p._new_id(6), self.clock() + 12000)
        self.p.buff_stacks[zoro.KIEM_Y_BUFF] = 2
        self.p.buff_started[zoro.KIEM_Y_BUFF] = self.clock()
        self.assertFalse(self.p._sync_space_timer(self.clock()) and self.p.space_next_charge)
        self.assertEqual(self.p.space_next_charge, 0)
        # Can still fire tier 0 then held tier 2 even at 2 Kiem Y.
        self.run_ms(400)
        self.assertTrue(self.cast(2, 200))
        self.assertEqual(self.p.space_charges, [False, False, True])
        self.run_ms(400)
        self.assertTrue(self.cast(2, 200))
        self.assertEqual(self.p.space_charges, [False, False, False])

    def test_space_chains_three_separate_inputs_without_a_gap_and_stops_at_zero(self):
        now = self.clock()
        self.p._add_kiem_y(6, now)
        for dx, dy, left in [(200, 0, 2), (0, 200, 1), (-200, 0, 0)]:
            request = struct.pack('<IIBhh', self.p.scene_id, 0, 2, X + dx, Y + dy)
            packets = self.arena.handle_for(self.p.id, 503, request)
            self.assertEqual(self.p.space_count, left)
            button = next(body for kind, body in packets if kind == 1579)
            _, slot, count, end, next_charge = struct.unpack_from('<IBbQQ', button)
            self.assertEqual((slot, count), (2, left))
            self.assertLessEqual(end, now)
            self.assertEqual(next_charge, now + 6500)
        self.assertFalse(self.cast(2))
        shots = [args[1][0] for _, _, _, args in self.arena.pending if args and args[0] == 'flight']
        self.assertEqual(len(shots), 3)
        self.assertCountEqual([f['end'] for f in shots], [(X + 570, Y), (X, Y + 633), (X - 696, Y)])
        self.run_ms(6480)
        self.assertFalse(self.cast(2))
        self.run_ms(20)
        self.assertEqual(self.p.space_charges, [True, False, False])
        self.assertEqual(self.p.space_next_charge, now + 13000)
        self.p._add_kiem_y(1, self.clock())
        self.run_ms(6500)
        self.assertEqual(self.p.space_charges, [True, True, False])
        self.p._add_kiem_y(1, self.clock())
        self.run_ms(6500)
        self.assertEqual(self.p.space_charges, [True, True, True])
        self.assertEqual(self.p.space_next_charge, 0)

    def test_two_stored_slashes_can_be_used_immediately_after_dai_tram(self):
        now = self.clock()
        self.p._add_kiem_y(3, now)
        for _ in range(5):
            self.p._gain_sat_kiem(now)
        self.assertTrue(self.cast(2))
        self.assertEqual(self.p.space_count, 2)
        self.assertTrue(self.cast(2))
        self.assertEqual(self.p.space_charges, [False, True, False])
        self.assertTrue(self.cast(2))
        self.assertFalse(self.cast(2))
        self.assertEqual(self.p.space_next_charge, now + 6500)

    def test_chaining_two_stored_slashes_preserves_an_existing_recharge(self):
        self.p._add_kiem_y(6, self.clock())
        self.assertTrue(self.cast(2))
        deadline = self.p.space_next_charge
        self.run_ms(600)
        self.assertTrue(self.cast(2))
        self.assertEqual(self.p.space_charges, [False, False, True])
        self.assertTrue(self.cast(2))
        self.assertEqual(self.p.space_count, 0)
        self.assertEqual(self.p.space_next_charge, deadline)

    def test_kiem_y_hold_12s_refresh_decay_1_per_sec_speed_and_healing(self):
        base_speed = self.p._speed(self.clock())
        self.p._add_kiem_y(20, self.clock())
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 20)
        # +10% movement speed at 20 stacks
        self.assertAlmostEqual(self.p._speed(self.clock()), round(base_speed * 1.10), delta=1)
        # +10% healing received (applies to both heals and lifesteal via restore_hp)
        self.p.hp = D(500000)
        self.p.restore_hp(D(1000), self.clock())
        self.assertEqual(self.p.hp, D(501100))
        # Casting Space does not consume Kiem Y
        self.assertTrue(self.cast(2, 200))
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 20)
        # Refreshing resets the 12 s timer
        self.run_ms(10000)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 20)
        self.p._add_kiem_y(1, self.clock())
        self.run_ms(11980)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 20)
        # At 12 s -> drops 1 stack, then 1 every 1 s
        self.run_ms(20)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 19)
        self.run_ms(1000)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 18)
        self.run_ms(1000)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 17)
        # Death clears all Kiem Y
        self.p.commit_hp(D(0), self.clock())
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 0)
        self.assertFalse(self.p.has_buff(zoro.KIEM_Y_BUFF, self.clock()))


class SatKiemAndTamKiemTest(ZoroReworkBase):
    def test_one_wave_hitting_multiple_enemies_gives_only_one_sat_kiem_and_ignores_barrels(self):
        # First hit a barrel (map_object): must NOT grant Sat Kiem
        barrel = _bot(10000019, 4)
        barrel.update(map_object=True)
        from bangbang.engine.battle_runtime import TankActions
        b_actor = TankActions(self.arena, 4, barrel, 2, (X + 60, Y))
        b_actor.position = (X + 60, Y)
        b_actor.max_hp = b_actor.hp = D(10**7)
        self.arena.actors[4] = b_actor
        self.foe.position = (X + 900, Y)
        self.foe2.position = (X + 950, Y)
        self.assertTrue(self.cast(2, 200))
        self.run_ms(400)
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        # Now hit 2 real tanks with 1 wave -> +1 only
        self.p.space_charges = [True, False, False]
        self.p.cooldowns[2] = 0
        self.foe.position = (X + 100, Y)
        self.foe2.position = (X + 180, Y)
        self.assertTrue(self.cast(2, 300))
        self.run_ms(500)
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 1)
        # Hitting a robot counts as a real enemy
        self.p.space_charges = [True, False, False]
        self.p.cooldowns[2] = 0
        robo_info = dict(_bot(10000019, 5), npc_template=20001, robo=True)
        robo = TankActions(self.arena, 5, robo_info, 2, (X + 100, Y))
        robo.position = (X + 100, Y)
        robo.max_hp = robo.hp = D(10**7)
        self.arena.actors = {self.p.id: self.p, robo.id: robo}
        self.assertTrue(self.cast(2, 200))
        self.run_ms(400)
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 2)

    def test_sat_kiem_uses_target_max_hp_and_caps_at_five_stacks(self):
        self.foe.max_hp = D(20000)
        for stacks, bonus in enumerate((0, 600, 1200, 1800, 2400, 3000, 3000)):
            with self.subTest(stacks=stacks):
                if stacks:
                    self.p._gain_sat_kiem(self.clock())
                self.foe.hp = D(12000)
                self.p.damage(D(100), self.clock(), target=self.foe, ignore_armor=True)
                self.assertEqual(D(12000) - self.foe.hp, D(100 + bonus))

    def test_space_missing_hp_does_not_trigger_sat_kiem_a_second_time(self):
        self.arena.actors = {self.p.id: self.p, self.foe.id: self.foe}
        self.foe.max_hp, self.foe.hp = D(10000), D(6000)
        for _ in range(4):
            self.p._gain_sat_kiem(self.clock())
        self.assertTrue(self.cast(2))
        self.run_ms(300)
        attack = self.p.combat_stat('iAttack', self.clock())
        true_hits = [(ratio, extra) for _, ratio, school, _, extra in self.log if school == 'true']
        self.assertCountEqual(true_hits, [(D(1200) / attack, True), (D(200) / attack, False)])
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 5)

    def test_sat_kiem_bonuses_duration_and_death_clear(self):
        base_speed = self.p._speed(self.clock())
        for _ in range(4):
            self.p._gain_sat_kiem(self.clock())
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 4)
        self.assertFalse(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        # +20% speed at 4 stacks
        self.assertAlmostEqual(self.p._speed(self.clock()), round(base_speed * 1.20), delta=1)
        # Four stacks add 12% of the target's max HP once, but steal only 8% of the primary hit.
        self.p.hp = D(500000)
        self.log.clear()
        self.p.damage(D(1000), self.clock(), target=self.foe, school='true')
        self.assertEqual(self.log[0][2], 'true')
        self.assertEqual(self.log[1][2], 'true')
        self.assertTrue(self.log[1][4])  # no_proc=True
        self.assertEqual(len(self.log), 2)
        self.assertEqual(self.p.hp, D(500080))
        # Periodic damage (burn/poison) gets NO bonus true damage and NO bonus lifesteal
        self.p.hp = D(500000)
        self.log.clear()
        self.p.damage(D(1000), self.clock(), target=self.foe, school='true', periodic=True)
        self.assertEqual(len(self.log), 1)
        self.assertEqual(self.p.hp, D(500000))
        # Refreshing resets 15 s expiry; at expiry all stacks clear
        self.run_ms(14000)
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 4)
        self.p._gain_sat_kiem(self.clock())
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 5)
        self.assertTrue(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        self.run_ms(14980)
        self.assertTrue(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        self.run_ms(40)
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.assertFalse(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        # Death clears all stacks and buff 351433
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.assertTrue(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        self.p.commit_hp(D(0), self.clock())
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.assertFalse(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))

    def test_dai_tram_thien_fires_one_wave_hits_once_and_keeps_space_charges(self):
        self.p._add_kiem_y(20, self.clock())
        self.p.space_charges = [True, False, True]
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.assertEqual(struct.unpack_from('<I', self.p._cooldown(2)[1])[0], zoro.TAM_KIEM_SKILL)
        self.foe.position = (X + 40, Y)
        self.arena.actors = {self.p.id: self.p, self.foe.id: self.foe}
        self.assertTrue(self.cast(2, 200))
        flights = [args[1][0] for _, _, cb, args in self.arena.pending if args and args[0] == 'flight']
        self.assertEqual(len(flights), 1)
        self.assertTrue(all(f['template'] == zoro.TAM_KIEM_SKILL for f in flights))
        self.assertTrue(all(f['speed'] == zoro.SPACE_SPEED for f in flights))
        self.assertTrue(all(f['through_walls'] for f in flights))
        self.assertEqual(flights[0]['end'], (X + 960, Y))
        # Does NOT spend Space charges, clears Sat Kiem & buff 351433
        self.assertEqual(self.p.space_charges, [True, False, True])
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.assertFalse(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        # One hit at 400% * 2 * 1.2 on centre, knockup 1000 ms, Oni mark.
        self.log.clear()
        self.run_ms(400)
        self.assertEqual(self.log, [(self.foe.id, D('9.6'), 'physical', False, False)])
        self.assertTrue(self.foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))
        self.assertTrue(self.foe.has_buff(zoro.MARK_MAIN, self.clock()))
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.run_ms(700)
        self.assertFalse(self.foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))

    def test_dai_tram_knocks_up_for_one_second_then_slows_for_one_second(self):
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        base = self.foe._speed(self.clock())
        self.assertTrue(self.cast(2))
        self.run_ms(120)
        hit = self.foe.buff_started[zoro.TAM_KIEM_KNOCKUP]
        self.run_ms(hit + 980 - self.clock())
        self.assertTrue(self.foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))
        self.assertFalse(self.foe.has_buff(zoro.SPACE_SLOW_BUFF, self.clock()))
        self.run_ms(20)
        self.assertFalse(self.foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))
        self.assertEqual(self.foe.buff_started.get(zoro.SPACE_SLOW_BUFF), hit + 1000)
        self.assertAlmostEqual(self.foe._speed(self.clock()), base * .25, delta=.5)
        self.assertTrue(self.foe2.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))
        self.run_ms(980)
        self.assertAlmostEqual(self.foe._speed(self.clock()), base * .25, delta=.5)
        self.run_ms(20)
        self.assertEqual(self.foe._speed(self.clock()), base)
        self.assertTrue(self.foe2.has_buff(zoro.SPACE_SLOW_BUFF, self.clock()))

    def test_cleansed_knockup_does_not_reapply_control_at_old_expiry(self):
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.assertTrue(self.cast(2))
        self.run_ms(300)
        self.foe.remove_buff(zoro.TAM_KIEM_KNOCKUP, self.clock())
        self.run_ms(1000)
        self.assertFalse(self.foe.has_buff(zoro.SPACE_SLOW_BUFF, self.clock()))
        self.assertTrue(self.foe2.has_buff(zoro.SPACE_SLOW_BUFF, self.clock()))

    def test_dai_tram_thien_pierces_both_edges_once(self):
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.foe.position = (X + 155, Y - 89)
        self.foe2.position = (X + 780, Y + 450)
        self.assertTrue(self.cast(2, 100))
        self.run_ms(300)
        self.assertEqual([r[0] for r in self.log], [self.foe.id])
        self.run_ms(1050)
        self.assertEqual([r[0] for r in self.log], [self.foe.id, self.foe2.id])
        for row, angle in zip(self.log, (math.atan2(89, 155), math.atan2(450, 780))):
            self.assertAlmostEqual(float(row[1]), 8 * (1.2 - .7 * math.degrees(angle) / 30))
        self.assertTrue(self.foe2.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))

    def test_dai_tram_doubles_max_space_even_with_no_kiem_y_or_charges(self):
        for available in ([True, False, False], [False, False, False]):
            with self.subTest(available=available):
                for _ in range(5):
                    self.p._gain_sat_kiem(self.clock())
                self.p.space_charges = available.copy()
                self.log.clear()
                self.assertTrue(self.cast(2, 100))
                self.run_ms(500)
                self.assertEqual(self.log[0][1], D('9.6'))
                self.assertEqual(self.p.space_charges, available)

    def test_dai_tram_thien_grazes_both_hulls_without_hitting_twice(self):
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.foe.position = (X + 200, Y + 120)
        self.foe2.position = (X + 400, Y - 232)
        self.assertTrue(self.cast(2, 100))
        self.run_ms(680)
        self.assertEqual([(r[0], r[1]) for r in self.log if r[2] == 'physical'],
                         [(self.foe.id, D('4')), (self.foe2.id, D('4'))])
        for foe in (self.foe, self.foe2):
            self.assertTrue(foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))

    def test_dai_tram_thien_misses_outside_sector_and_past_tip(self):
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.foe.position = (X + 200, Y + 158)  # hull more than 36 px from nearest tip
        self.foe2.position = (X + 1010, Y)
        self.assertTrue(self.cast(2, 100))
        self.run_ms(1350)
        self.assertEqual(self.log, [])


class DaiTramThienGeometryTest(unittest.TestCase):
    def test_arc_rotates_and_opens_thirty_degrees_per_side(self):
        from types import SimpleNamespace
        for angle in range(0, 360, 15):
            def point(r, offset=0):
                a = math.radians(angle + offset)
                return (45 + r * math.cos(a), 63 + r * math.sin(a))
            flight = dict(start=point(0), end=point(650))
            for offset in (-37, -31, -30, -20, 0, 20, 30, 31, 37, 180):
                target = SimpleNamespace(position_at=lambda now: point(300, offset))
                hit = zoro._arc_contact(flight, point(260), point(270), target, 0, 20, 36)
                if abs(offset) <= 30:
                    self.assertAlmostEqual(hit, 0.4)
                elif abs(offset) == 31:
                    self.assertIsNotNone(hit)
                    self.assertGreater(hit, .4)
                    self.assertLess(hit, .5)
                else:
                    self.assertIsNone(hit)

    def test_moving_hull_can_clip_a_tip_while_its_centre_stays_outside(self):
        from types import SimpleNamespace
        # The top tip travels from (190.5, 110) to (204.4, 118).
        flight = dict(start=(0, 0), end=(960, 0))
        target = SimpleNamespace(position_at=lambda t: (200, 160 - t))
        hit = zoro._arc_contact(flight, (220, 0), (236, 0), target, 0, 20, 36)
        self.assertIsNotNone(hit)
        self.assertTrue(.5 <= hit < .51)
        target.position_at = lambda t: (200, 160)
        self.assertIsNone(zoro._arc_contact(flight, (220, 0), (236, 0), target, 0, 20, 36))

    def test_dash_can_cross_both_faces_between_ticks(self):
        from types import SimpleNamespace
        flight = dict(start=(0, 0), end=(650, 0))
        target = SimpleNamespace(position_at=lambda now: (300 - 10 * now, 0))
        hit = zoro._arc_contact(flight, (200, 0), (210, 0), target, 0, 20, 36)
        self.assertAlmostEqual(hit, 64 / 210)
        target.position_at = lambda now: (200, -200 + 20 * now)
        self.assertIsNotNone(zoro._arc_contact(flight, (200, 0), (210, 0), target, 0, 20, 36))

    def test_rectangular_targets_need_an_edge_inside_the_swept_arc(self):
        from types import SimpleNamespace
        flight = dict(start=(0, 0), end=(650, 0))
        target = SimpleNamespace(map_rect=(205, -20, 220, 20))
        self.assertAlmostEqual(zoro._arc_contact(flight, (200, 0), (210, 0), target, 0, 20, 36), .5)
        target.map_rect = (200, 130, 210, 145)
        self.assertIsNone(zoro._arc_contact(flight, (0, 0), (650, 0), target, 0, 20, 36))
        target.map_rect = (200, 115, 210, 145)
        self.assertIsNotNone(zoro._arc_contact(flight, (0, 0), (650, 0), target, 0, 20, 36))


class ESkillTest(ZoroReworkBase):
    def test_e_miss_grants_one_stack_after_dashing_and_unlocks_next_space(self):
        self.p._add_kiem_y(2, self.clock())
        self.assertTrue(self.cast(1, -456))
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 2)
        self.run_ms(80)
        self.assertEqual(self.log, [])
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 3)
        self.assertTrue(self.p.space_charges[1])

    def test_e_one_enemy_grants_one_stack_even_if_a_barrel_is_in_the_way(self):
        self.foe2.info['map_object'] = True
        self.assertTrue(self.cast(1, 456))
        self.run_ms(80)
        self.assertCountEqual([row[0] for row in self.log], [self.foe.id, self.foe2.id])
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 1)

    def test_e_three_enemies_unlock_large_space_and_respect_stack_cap(self):
        from bangbang.engine.battle_runtime import TankActions
        self.arena.actors[4] = TankActions(self.arena, 4, dict(_bot(10000019, 4), npc_template=20001, robo=True),
                                          2, (X + 300, Y))
        self.p._add_kiem_y(3, self.clock())
        self.assertTrue(self.cast(1, 456))
        self.run_ms(80)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 6)
        self.assertTrue(self.p.space_charges[2])
        self.p._add_kiem_y(13, self.clock())
        self.foe.commit_hp(D(0), self.clock())
        self.assertTrue(self.cast(1, -456))
        self.run_ms(80)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 20)

    def test_e_dash_grants_two_stacks_for_two_enemies_and_cannot_recast(self):
        self.foe.position = (X + 120, Y)
        self.foe2.position = (X + 260, Y)
        begin = self.clock()
        self.assertTrue(self.cast(1, 456))
        self.run_ms(80)
        self.assertFalse(self.p.has_buff(351204, self.clock()))
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 2)
        self.assertTrue(self.p.has_buff(351205, self.clock()))
        self.assertTrue(self.p.has_buff(351206, self.clock()))
        self.assertEqual(self.p.position_at(self.clock()), (X + 456, Y))
        self.assertCountEqual([(row[0], row[1]) for row in self.log],
                              [(self.foe.id, D('2.07')), (self.foe2.id, D('2.07'))])
        self.assertAlmostEqual(self.p.cooldowns[1], begin + 10000, delta=5)
        for wait in (0, 1000, 1800, 400):
            self.run_ms(wait)
            button = struct.unpack_from('<IBbQQ', self.p._cooldown(1)[1])
            self.assertEqual(button, (351201, 1, -1, self.p.cooldowns[1], 0))
            self.assertFalse(self.cast(1, -200))
            self.assertFalse(bot_ai05.recast(self.p, 1, self.clock()))
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 2)
        self.assertEqual(len(self.log), 2)

    def test_marked_kill_during_cooldown_allows_a_new_dash(self):
        self.assertTrue(self.cast(1, 456))
        self.run_ms(80)
        self.foe.commit_hp(D(0), self.clock())
        self.assertTrue(self.cast(1, -456))
        self.run_ms(80)
        self.assertEqual(self.p.position_at(self.clock()), (X, Y))
        self.assertFalse(self.cast(1, 200))


class RGuardTest(ZoroReworkBase):
    def test_reflect_damage_depends_on_offset_per_enemy_not_distance_or_hit_order(self):
        # One reflected shot grazes the near target and continues through the far target's centre.
        self.foe.position = (X + 120, Y - 36)
        self.foe2.position = (X + 330, Y)
        self.cast(10, 100)
        self.assertTrue(self.bullet((X + 150, Y)))
        self.run_ms(40)
        self.assertTrue(self.p._reflect_reply((X + 400, Y), self.clock()))
        self.run_ms(1200)
        self.assertEqual(self.log, [
            (self.foe.id, D('0.75'), 'physical', False, False),
            (self.foe2.id, D('1.8'), 'physical', False, False),
        ])

    def test_melee_counter_scales_along_its_own_axis_and_keeps_hit_width(self):
        self.foe.position = (X, Y + 240)
        self.foe2.position = (X + 18, Y + 100)
        self.cast(10, 0, 100)
        self.strike(raw=1000)
        self.run_ms(1100)
        self.assertEqual(self.log, [
            (self.foe2.id, D('1.275'), 'physical', False, False),
            (self.foe.id, D('1.8'), 'physical', False, False),
        ])

    def test_reflect_falloff_is_linear_and_symmetric_on_a_diagonal(self):
        flight = dict(template=zoro.REFLECT_SKILL, start=(10, 20), end=(310, 420))
        for distance, expected in [(0, '1.20'), (9, '1.025'), (18, '0.85'), (27, '0.675'), (36, '0.50'), (90, '0.50')]:
            for sign in (-1, 1):
                point = (160 - sign * distance * .8, 220 + sign * distance * .6)
                self.assertAlmostEqual(zoro._wave_multiplier(flight, point), D(expected))

    def test_reflect_uses_the_target_position_at_contact_not_end_of_tick(self):
        from unittest.mock import patch
        now = self.clock()
        flight = dict(template=zoro.REFLECT_SKILL, start=(X, Y), end=(X + 480, Y),
                      source_generation=self.p.generation, previous=now - 20, reflected=True,
                      raw=self.p.combat_stat('iAttack', now) * D('1.5'))
        with patch.object(self.foe, 'position_at', side_effect=lambda t: (X + 150, Y + (36 if t == now else 0))):
            self.p._skill_hit(flight, self.foe, now, .5)
        self.assertEqual(self.log[0][1], D('1.275'))

    def test_reflect_misses_outside_the_edge_on_both_sides(self):
        self.foe.position = (X + 180, Y + 37)
        self.foe2.position = (X + 220, Y - 37)
        self.cast(10, 100)
        self.assertTrue(self.bullet((X + 150, Y)))
        self.run_ms(40)
        self.assertTrue(self.p._reflect_reply((X + 400, Y), self.clock()))
        self.run_ms(1100)
        self.assertEqual(self.log, [])

    def test_frontal_guard_lasts_2s_blocks_front_and_sides_not_back_and_blocks_cc(self):
        self.cast(10, 100, 0)  # face East (0 deg)
        self.run_ms(1960)
        self.assertTrue(self.p.has_buff(351401, self.clock()))
        self.run_ms(60)
        self.assertFalse(self.p.has_buff(351401, self.clock()))

        self.p.cooldowns[10] = 0
        self.cast(10, 100, 0)
        # Front (0 deg) -> blocked + 60% reduction + CC rejected
        self.assertTrue(self.bullet((X + 120, Y), attack_key=(2, 1, 1, 1)))
        self.assertEqual(self.strike(raw=1000), 400)
        self.assertEqual(self.foe._buff(361402, self.clock(), self.p.id), [])
        self.assertTrue(self.p.has_buff(351401, self.clock()))
        # Side (90 deg, edge of 180 deg cone) -> protected
        self.foe.position = (X, Y + 120)
        self.assertTrue(self.bullet((X, Y + 120), attack_key=(2, 1, 1, 2)))
        self.assertEqual(self.strike(raw=1000), 400)
        # Back (180 deg) -> NOT protected, CC lands and breaks guard
        self.foe.position = (X - 120, Y)
        self.assertFalse(self.bullet((X - 120, Y), attack_key=(2, 1, 1, 3)))
        self.assertEqual(self.strike(raw=1000), 1000)
        self.assertTrue(self.foe._buff(361402, self.clock(), self.p.id))
        self.assertFalse(self.p.has_buff(351401, self.clock()))

    def test_space_button_follows_the_next_slash(self):
        def shown():
            return struct.unpack_from('<I', self.p._cooldown(2)[1])[0]

        def pushed(ms):
            # Button ids sent to the player while time passes.
            ids, end = [], self.clock() + ms
            while self.clock() < end:
                self.run_ms(20)
                ids.append(self.p.space_shown)
            return ids

        self.assertEqual(shown(), 351301)
        self.p._add_kiem_y(6, self.clock())
        self.p.space_charges = [True, True, True]
        self.p.space_next_charge = 0
        self.assertEqual(shown(), 351301)
        self.cast(2, 100, 0)  # small
        self.run_ms(420)
        self.assertEqual(shown(), 351301)  # medium is next
        self.cast(2, 100, 0)  # medium
        self.assertEqual((shown(), self.p.space_shown), (351322, 351322))  # large is next
        ids = pushed(6500)  # the small slash recharges and takes priority again
        self.assertEqual((ids[0], ids[-1]), (351322, 351301))
        self.assertTrue(self.p.space_charges[0] and self.p.space_charges[2])
        # 20 Kiem Y: even the small slash is maximum size.
        self.p._add_kiem_y(20, self.clock())
        self.assertEqual(pushed(40)[-1], 351322)
        # Tam Kiem still wins over both.
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.assertEqual(shown(), zoro.TAM_KIEM_SKILL)

    def test_space_and_tam_kiem_usable_while_guarding(self):
        self.cast(10, 100, 0)  # guard faces East
        self.assertFalse(self.p.skill_sealed(2, self.clock()))
        self.cast(2, 0, 100)  # slash South: the guard keeps facing East
        self.assertFalse(self.p.space_charges[0])
        self.assertTrue(self.p.has_buff(351401, self.clock()))
        self.assertTrue(self.bullet((X + 120, Y), attack_key=(2, 1, 1, 1)))
        self.assertFalse(self.bullet((X - 120, Y), attack_key=(2, 1, 1, 2)))
        self.run_ms(450)
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.assertTrue(self.p.tam_kiem_ready(self.clock()))
        self.cast(2, 100, 0)
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.assertIsNotNone(self.p.guard)

    def test_volley_shares_one_stack_and_unlimited_parry_stacks_and_burn_ignored(self):
        self.cast(10, 100, 0)
        # 3 pellets sharing one attack_key -> 1 Kiem Y stack only
        for i in range(3):
            self.assertTrue(self.bullet((X + 150, Y), attack_key=(2, 1, 1, 50)))
        self.run_ms(40)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 1)
        # Periodic burn is NOT parried
        self.strike(raw=1000, periodic=True)
        self.run_ms(40)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 1)
        # Unlimited parries across distinct volleys (test up to 5)
        for v in range(4):
            self.assertTrue(self.bullet((X + 150, Y), attack_key=(2, 1, 1, 100 + v)))
        self.run_ms(40)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 5)
        # Melee counter: 300 ms gap per attacker
        self.strike(raw=1000)
        self.strike(raw=1000)
        self.run_ms(40)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 6)
        self.run_ms(300)
        self.strike(raw=1000)
        self.run_ms(40)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 7)


class PassiveCheckpointSkinBotTest(ZoroReworkBase):
    def test_passive_mark_cdr_including_space_charge_and_kill_reset(self):
        self.p._add_kiem_y(2, self.clock())
        self.p._mark(self.foe, self.clock(), self.p.generation)
        self.p.hp = D(500000)
        self.p.space_charges = [False, False, False]
        self.p.space_next_charge = self.clock() + 5000
        self.p.cooldowns[1] = self.clock() + 5000
        self.p.cooldowns[10] = self.clock() + 5000
        before_e = self.p.cooldowns[1]
        before_sp = self.p.space_next_charge
        self.assertTrue(self.cast(0, 100))
        self.run_ms(300)
        self.assertEqual(self.p.cooldowns[1], before_e - 500)
        self.assertEqual(self.p.space_next_charge, before_sp - 500)
        # Heal = 25% AP * (1 + 2 * 0.005)
        expected_heal = self.p.combat_stat('iAttack', self.clock()) * D('0.25') * D('1.01')
        self.assertGreater(self.p.hp, D(500000))
        self.assertAlmostEqual(float(self.p.hp - D(500000)), float(expected_heal), delta=1.0)
        # Kill marked foe resets E immediately
        self.foe.commit_hp(D(0), self.clock())
        self.assertLessEqual(self.p.cooldowns[1], self.clock())

    def test_checkpoint_roundtrip_and_resume_packets(self):
        self.p._add_kiem_y(6, self.clock())
        self.p._gain_sat_kiem(self.clock())
        self.p.cast(1, self.p.position, (X + 400, Y), 0, self.clock())
        self.run_ms(80)
        self.p.cast(10, self.p.position, (X, Y - 100), 0, self.clock())
        self.p.space_charges = [False, True, True]
        self.p._sync_space_timer(self.clock())
        real_dmg = self.p.damage
        del self.p.damage
        saved = dump_arena(self.arena)
        self.p.damage = real_dmg
        restored = restore_arena(self.arena.state, saved, clock=self.clock)
        rp = restored.player
        self.assertEqual(rp.kiem_y_stacks(self.clock()), self.p.kiem_y_stacks(self.clock()))
        self.assertEqual(rp.sat_kiem_stacks(self.clock()), 1)
        self.assertEqual(rp.space_charges, [False, True, True])
        self.assertGreater(rp.space_next_charge, self.clock())
        self.assertEqual(rp.cooldowns[1], self.p.cooldowns[1])
        self.assertIsNotNone(rp.guard)
        self.assertAlmostEqual(rp.guard['angle'], self.p.guard['angle'], places=5)
        packets = resume_packets(restored)
        self.assertIn(rp._cooldown(1, True), packets)
        self.assertEqual(struct.unpack_from('<I', rp._cooldown(1)[1])[0], 351201)

    def test_skin_translation_maps_base_ids_and_keeps_new_ids(self):
        import json, pathlib
        cat = json.loads(pathlib.Path('assets/html5/m6_asset_catalog.json').read_text(encoding='utf-8'))
        skins = cat['dependencyManifests']['tanks']['10000077']['skins']
        old_maps = dict(skin_effects._maps)
        try:
            for ext in (10641, 10642):
                remap = skins[str(ext)]['presentationRemap']
                skin_effects._maps[ext] = {
                    'tank': 10000077,
                    **{k: {int(a): int(b) for a, b in remap.get(k, {}).items()} for k in ('skill', 'buff', 'scene', 'npc')},
                }
            for ext, skill_map in ((10641, {351201: 467201, 351301: 467301, 351401: 467401}),
                                   (10642, {351201: 468201, 351301: 468301, 351401: 468401})):
                state = dict(self.arena.state, tank_ext=ext)
                pkts = [
                    (1572, struct.pack('<IBbQQI', 351301, 2, 1, 0, 0, 1)),
                    (1572, struct.pack('<IBbQQI', 351321, 2, -1, 0, 0, 1)),
                    (1572, struct.pack('<IBbQQI', 351201, 1, -1, 0, 0, 1)),
                ]
                out = skin_effects.translate_packets(pkts, state, self.arena)
                self.assertEqual(struct.unpack_from('<I', out[0][1])[0], skill_map[351301])
                self.assertEqual(struct.unpack_from('<I', out[1][1])[0], 351321)
                self.assertEqual(struct.unpack_from('<I', out[2][1])[0], skill_map[351201])
        finally:
            skin_effects._maps.clear()
            skin_effects._maps.update(old_maps)

    def test_bot_ai05_rules(self):
        now = self.clock()
        brain = {'bullets': [{'pos': (X + 200, Y), 'velocity': (-500, 0), 'observed_at': now}]}
        target = {'id': 2, 'pos': (X + 400, Y), 'hp': 1.0, 'ai05_mark': False}
        ch = bot_ai05.choices(self.p, brain, target, [target], target['pos'], False, False, now)
        r_choice = [c for c in ch if c[0] == 10]
        self.assertTrue(r_choice and r_choice[0][1][0] > X)
        self.assertFalse(bot_ai05.recast(self.p, 1, now))
        # Empowered Space reaches beyond a maxed normal slash.
        for _ in range(5):
            self.p._gain_sat_kiem(now)
        far_target = {'id': 2, 'pos': (X + 950, Y), 'hp': 1.0, 'ai05_mark': False}
        ch = bot_ai05.choices(self.p, {}, far_target, [far_target], far_target['pos'], False, False, now)
        self.assertIn((2, far_target['pos'], 2), ch)
        self.assertTrue(bot_ai05.recast(self.p, 2, now))


if __name__ == '__main__':
    unittest.main()
