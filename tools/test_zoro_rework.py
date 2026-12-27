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
        # Spend tier 1 too after 400 ms gap
        self.run_ms(400)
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

    def test_order_smallest_first_gap_400ms_and_recharge_7s_with_cdr(self):
        self.p._add_kiem_y(6, self.clock())
        self.p.space_charges = [False, True, True]
        self.p._sync_space_timer(self.clock())
        self.p.cooldowns[2] = 0
        # Always casts smallest available (tier 1 -> size 1.3 at 6 Kiếm Ý)
        expected_size, _, _ = self.p.space_stats(1, 6)
        self.assertTrue(self.cast(2, 200))
        flight = next(args[1][0] for _, _, cb, args in self.arena.pending if args and args[0] == 'flight')
        self.assertEqual(flight['context']['size'], expected_size)
        self.assertEqual(self.p.space_charges, [False, False, True])
        # 400 ms gap enforced
        self.run_ms(380)
        self.assertFalse(self.cast(2, 200))
        self.run_ms(20)
        self.assertTrue(self.cast(2, 200))
        self.assertEqual(self.p.space_charges, [False, False, False])
        # Refresh Kiem Y so stacks stay at 6 during the 21 s recharge window
        start_next = self.p.space_next_charge
        self.assertTrue(start_next > self.clock())
        self.run_ms(start_next - self.clock())
        self.assertEqual(self.p.space_charges, [True, False, False])
        self.p._add_kiem_y(1, self.clock())
        self.run_ms(7000)
        self.assertEqual(self.p.space_charges, [True, True, False])
        self.p._add_kiem_y(1, self.clock())
        self.run_ms(7000)
        self.assertEqual(self.p.space_charges, [True, True, True])
        self.assertEqual(self.p.space_next_charge, 0)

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

    def test_sat_kiem_bonuses_duration_and_death_clear(self):
        base_speed = self.p._speed(self.clock())
        for _ in range(4):
            self.p._gain_sat_kiem(self.clock())
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 4)
        self.assertFalse(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        # +20% speed at 4 stacks
        self.assertAlmostEqual(self.p._speed(self.clock()), round(base_speed * 1.20), delta=1)
        # Direct damage gets +8% true damage (no_proc=True, does not recurse) + 8% lifesteal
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

    def test_tam_kiem_fires_3_waves_hits_once_knocks_up_800ms_and_keeps_space_charges(self):
        self.p._add_kiem_y(20, self.clock())
        self.p.space_charges = [True, False, True]
        for _ in range(5):
            self.p._gain_sat_kiem(self.clock())
        self.assertEqual(struct.unpack_from('<I', self.p._cooldown(2)[1])[0], zoro.TAM_KIEM_SKILL)
        # Put foe right in front so all 3 overlapping lanes cross its hitbox
        self.foe.position = (X + 40, Y)
        self.arena.actors = {self.p.id: self.p, self.foe.id: self.foe}
        self.assertTrue(self.cast(2, 200))
        flights = [args[1][0] for _, _, cb, args in self.arena.pending if args and args[0] == 'flight']
        self.assertEqual(len(flights), 3)
        self.assertTrue(all(f['template'] == zoro.TAM_KIEM_SKILL for f in flights))
        self.assertTrue(all(f['speed'] == zoro.TAM_KIEM_SPEED for f in flights))
        self.assertTrue(all(f['through_walls'] for f in flights))
        # Angles are -20, 0, +20 degrees
        angles = sorted(round(math.degrees(math.atan2(f['end'][1] - f['start'][1], f['end'][0] - f['start'][0]))) for f in flights)
        self.assertEqual(angles, [-20, 0, 20])
        # Does NOT spend Space charges, clears Sat Kiem & buff 351433
        self.assertEqual(self.p.space_charges, [True, False, True])
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.assertFalse(self.p.has_buff(zoro.TAM_KIEM_BUFF, self.clock()))
        # Wait for hits: 1 hit only at 500% (independent of 20 Kiem Y), knockup 800 ms, Oni mark
        self.log.clear()
        self.run_ms(400)
        self.assertEqual(self.log, [(self.foe.id, D('5.0'), 'physical', False, False)])
        self.assertTrue(self.foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))
        self.assertTrue(self.foe.has_buff(zoro.MARK_MAIN, self.clock()))
        self.assertEqual(self.p.sat_kiem_stacks(self.clock()), 0)
        self.run_ms(700)
        self.assertFalse(self.foe.has_buff(zoro.TAM_KIEM_KNOCKUP, self.clock()))


class ESkillTest(ZoroReworkBase):
    def test_e1_no_scatter_plus_one_kiem_y_and_e2_scales_with_kiem_y_per_target(self):
        self.foe.position = (X + 120, Y)
        self.foe2.position = (X + 260, Y)
        begin = self.clock()
        self.assertTrue(self.cast(1, 456))
        self.run_ms(80)
        # E1 grants no scatter buff 351204 and only +1 Kiem Y even when hitting 2 enemies
        self.assertFalse(self.p.has_buff(351204, self.clock()))
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 1)
        self.assertTrue(self.p.has_buff(351205, self.clock()))
        self.assertTrue(self.p.has_buff(351206, self.clock()))
        self.assertEqual(struct.unpack_from('<I', self.p._cooldown(1)[1])[0], zoro.E2_SKILL)
        self.assertAlmostEqual(self.p.cooldowns[1], begin + 10000, delta=5)
        # Place both enemies in front of dashed Zoro; E2 scales by (1 + 0.025 * 1) = 1.025
        pos = self.p.position_at(self.clock())
        self.foe.position = (pos[0] + 100, pos[1])
        self.foe2.position = (pos[0] + 220, pos[1])
        self.log.clear()
        self.assertTrue(self.cast(1, 200))
        flight = next(args[1][0] for _, _, cb, args in self.arena.pending if args and args[0] == 'flight')
        self.assertEqual(flight['template'], zoro.E2_SKILL)
        self.assertEqual(flight['speed'], zoro.E2_SPEED)
        self.assertTrue(flight['through_walls'])
        self.assertEqual(flight['context']['scale'], D('1.025'))
        self.run_ms(600)
        # +1 Kiem Y per target hit (1 + 2 = 3 -> unlocks Medium Space charge!)
        self.assertEqual(self.p.kiem_y_stacks(self.clock()), 3)
        self.assertEqual(self.p.space_charges, [True, True, False])
        # Each hit deals 200% * 1.025 = 205%
        e2_hits = [row for row in self.log if row[2] == 'physical']
        self.assertEqual(len(e2_hits), 2)
        self.assertTrue(all(row[1] == D('2.05') for row in e2_hits))
        # Cooldown still counted from E1 dash
        self.assertAlmostEqual(self.p.cooldowns[1], begin + 10000, delta=5)


class RGuardTest(ZoroReworkBase):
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
        ids = pushed(7000)  # the small slash recharges and takes priority again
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
        self.assertGreater(rp.e2_until, self.clock())
        self.assertIsNotNone(rp.guard)
        self.assertAlmostEqual(rp.guard['angle'], self.p.guard['angle'], places=5)
        packets = resume_packets(restored)
        self.assertTrue(any(code == 1579 and struct.unpack_from('<I', body)[0] == zoro.E2_SKILL for code, body in packets))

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
                    (1572, struct.pack('<IBbQQI', 351211, 1, -1, 0, 0, 1)),
                ]
                out = skin_effects.translate_packets(pkts, state, self.arena)
                self.assertEqual(struct.unpack_from('<I', out[0][1])[0], skill_map[351301])
                self.assertEqual(struct.unpack_from('<I', out[1][1])[0], 351321)
                self.assertEqual(struct.unpack_from('<I', out[2][1])[0], 351211)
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
        # E2 within 430
        self.p.e2_until = now + 2000
        ch = bot_ai05.choices(self.p, {}, target, [target], target['pos'], False, False, now)
        self.assertIn((1, target['pos'], 2), ch)
        # Tam Kiem within 600
        self.p.e2_until = 0
        for _ in range(5):
            self.p._gain_sat_kiem(now)
        far_target = {'id': 2, 'pos': (X + 590, Y), 'hp': 1.0, 'ai05_mark': False}
        ch = bot_ai05.choices(self.p, {}, far_target, [far_target], far_target['pos'], False, False, now)
        self.assertIn((2, far_target['pos'], 2), ch)
        self.assertTrue(bot_ai05.recast(self.p, 2, now))


if __name__ == '__main__':
    unittest.main()
