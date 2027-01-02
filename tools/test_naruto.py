import random
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.combat_math import D
from bangbang.engine.headless import VirtualClock


class NarutoTest(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=10000044, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=10000019, tank_level=1, name='Opponent', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player, self.target = self.arena.player, self.arena.bot
        self.player.position, self.target.position = (500, 540), (660, 540)
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()
        self.addCleanup(map_tick.stop)

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def cast(self, slot, aim=(900, 540)):
        request = struct.pack('<IIBhh', self.arena.scene_id, 0, slot, *aim)
        return self.arena.handle_for(self.player.id, 503, request)

    def test_base_skill_intervals_with_current_modifiers(self):
        for slot, duration in ((1, 7500), (2, 36000), (10, 12000)):
            with self.subTest(slot=slot):
                case = type(self)()
                case.setUp()
                self.addCleanup(case.doCleanups)
                expected = case.clock() + case.player.skill_cooldown(duration, slot)
                self.assertTrue(case.cast(slot))
                self.assertEqual(case.player.cooldowns[slot], expected)

    def test_interrupted_space_has_a_six_second_base_cooldown(self):
        self.assertTrue(self.cast(2))
        now = self.clock()
        self.player.interrupt(now)
        self.assertEqual(self.player.cooldowns[2], now + self.player.skill_cooldown(6000, 2))

    def test_basic_hit_refunds_five_percent_of_the_new_base_times(self):
        now = self.clock()
        for slot in (1, 2, 10):
            self.player.cooldowns[slot] = now + 10000
        self.player._basic_reward(self.target, now)
        for slot, refund in ((1, 375), (2, 1800), (10, 600)):
            self.assertEqual(self.player.cooldowns[slot], now + 10000 - refund)

    def test_clone_shot_contacts_edge_without_widening_basic(self):
        self.target.position = (660, 612)
        before = self.target.hp
        self.assertTrue(self.cast(0))
        self.tick(1000)
        self.assertEqual(self.target.hp, before)
        self.cast(1)
        self.cast(0)
        self.assertEqual(len(self.markers(self.tick(300))), 1)
        self.assertLess(self.target.hp, before)

    def test_rasengan_touches_hull_at_72(self):
        self.target.position = (660, 612)
        before = self.target.hp
        self.assertTrue(self.cast(10))
        self.tick(250)
        self.assertLess(self.target.hp, before)
        self.assertTrue(self.target.has_buff(318413, self.clock()))

    def test_just_beyond_hulls_misses_both_skills(self):
        self.target.position = (660, 613)
        before = self.target.hp
        self.cast(1)
        self.cast(0)
        self.tick(1000)
        self.assertEqual(self.target.hp, before)
        self.assertTrue(self.cast(10))
        self.tick(550)
        self.assertEqual(self.target.hp, before)

    def test_space_stops_at_aim_with_original_travel_speed(self):
        self.target.position = (764, 660)
        before = self.target.hp
        self.assertTrue(self.cast(2, (764, 540)))
        self.tick(749)  # 500 ms windup plus 264 / 1056 seconds of flight.
        self.assertFalse(self.player.fields)
        self.tick(1)
        field, = self.player.fields.values()
        self.assertEqual(field['pos'], (764, 540))
        self.assertLess(self.target.hp, before)
        self.assertEqual(self.player.mp, int(self.player.stats['iMp']) - 50)

    def test_space_splashes_moving_enemy_without_tracking(self):
        self.target.position = (764, 700)
        self.target.motion = ((764, 540), self.target.position, self.clock(), self.clock()+1000)
        before = self.target.hp
        self.cast(2, (764, 540))
        self.tick(750)
        field, = self.player.fields.values()
        self.assertEqual(field['pos'], (764, 540))
        self.assertLess(self.target.hp, before)

    def test_space_caps_range(self):
        self.target.position = (750, 790)
        self.cast(2, (1300, 540))
        self.tick(999)
        self.assertFalse(self.player.fields)
        self.tick(1)
        field, = self.player.fields.values()
        self.assertEqual(field['pos'], (1028, 540))

    def test_space_first_collision_still_detonates_early(self):
        self.cast(2, (900, 540))
        self.tick(640)
        field, = self.player.fields.values()
        self.assertEqual(field['pos'], (624, 540))

    def nine_tails(self):
        self.player._deal(self.target, 10, self.clock())
        self.player.on_target_death(self.target, self.clock())
        self.assertTrue(self.player.has_buff(318111, self.clock()))

    def vortex(self, count):
        self.target.hp = self.target.max_hp = D(100000)
        for ident in range(3, count + 2):
            other = type(self.target)(self.arena, ident, dict(self.target.info, object_id=ident, acct_id=1234+ident),
                                      self.target.camp, (660, 540 + 8 * ident))
            other.hp = other.max_hp = D(100000)
            self.arena.actors[ident] = other
        self.cast(2)
        for _ in range(60):
            self.tick(20)
            if self.player.fields:
                break
        self.assertEqual(len(self.player.fields), 1)
        return next(iter(self.player.fields.values()))

    def test_one_enemy_no_recast(self):
        self.vortex(1)
        self.assertIsNone(self.player.vortex_recast(self.clock()))
        self.assertFalse(self.cast(2))
        self.tick(4000)
        self.assertFalse(self.player.fields)

    def test_recast_rate_and_duration(self):
        for count, rate in ((2, 3), (3, 4), (4, 5), (5, 6), (6, 6)):
            with self.subTest(enemies=count):
                case = NarutoTest()
                case.setUp()
                self.addCleanup(case.doCleanups)
                field = case.vortex(count)
                actor = case.player
                impact = field['begin']
                cooldown = actor.cooldowns[2]
                self.assertEqual(struct.unpack_from('<IBbQ', actor._cooldown(2)[1]), (318301, 2, 1, 0))
                actor.mp = 0
                self.assertTrue(case.cast(2))
                self.assertEqual(field['end'], impact + rate * 2000)
                self.assertEqual(actor.cooldowns[2], cooldown)
                self.assertEqual(actor.mp, 0)
                self.assertFalse(case.cast(2))
                hp = case.target.hp
                case.tick((1000 + rate - 1) // rate - 1)
                self.assertEqual(case.target.hp, hp)
                case.tick(1)
                tick_damage = hp - case.target.hp
                self.assertGreater(tick_damage, 0)
                case.tick(field['end'] - case.clock() - 1)
                self.assertTrue(actor.fields)
                case.tick(1)
                self.assertFalse(actor.fields)
                self.assertAlmostEqual(hp-case.target.hp, tick_damage*2*rate*rate, delta=D('.01'))

    def test_late_recast_keeps_elapsed_time_and_checks_range(self):
        field = self.vortex(3)
        impact = field['begin']
        self.tick(1250)
        self.assertEqual(field['ticks'], 2)
        self.cast(2)
        self.assertEqual(field['end'], impact + 8000)
        self.target.position = (900, 540)
        hp = self.target.hp
        self.tick(125)
        self.assertEqual(field['ticks'], 3)
        self.assertEqual(self.target.hp, hp)
        self.target.position = (660, 540)
        self.tick(250)
        self.assertLess(self.target.hp, hp)
        self.assertEqual(field['ticks'], 4)

    def test_unused_recast_expires(self):
        field = self.vortex(2)
        self.tick(4000)
        self.assertFalse(self.player.fields)
        self.assertFalse(self.cast(2))
        self.assertEqual(field['ticks'], 8)
        self.assertEqual(struct.unpack_from('<bQ', self.player._cooldown(2)[1], 5), (-1, self.player.cooldowns[2]))


    def test_active_vortex_survives_resume(self):
        from bangbang.persistence.battle_persistence import dump_arena, restore_arena
        self.vortex(2)
        self.arena.state['bots'].append(dict(object_id=3, acct_id=1237, tank_id=10000019,
                                             tank_level=1, name='Opponent 2', side='enemies'))
        self.tick(1000)
        self.cast(2)
        self.tick(600)
        clock = VirtualClock(90000)
        arena = restore_arena(self.arena.state, dump_arena(self.arena), clock)
        arena.tick(clock.advance(4399))
        self.assertTrue(arena.player.fields)
        self.assertIsNone(arena.player.vortex_recast(clock()))
        arena.tick(clock.advance(1))
        self.assertFalse(arena.player.fields)

    def test_nine_tails_reduces_damage_until_expiry(self):
        def incoming(school):
            hp = self.player.hp
            self.target.damage(100, self.clock(), target=self.player, school=school, critical_handled=True)
            return hp - self.player.hp

        base = {school: incoming(school) for school in ('physical', 'energy', 'true')}
        self.nine_tails()
        for school, damage in base.items():
            expected = damage if school == 'true' else damage * D('.8')
            self.assertAlmostEqual(incoming(school), expected, delta=D('.001'))
        self.tick(5000)
        for school, damage in base.items():
            self.assertEqual(incoming(school), damage)

    def test_nine_tails_keeps_half_lifesteal_on_basic_and_e(self):
        self.player.hp = self.player.max_hp / 2
        self.nine_tails()
        for enhanced in (False, True):
            if enhanced:
                self.cast(1)
            hp, enemy_hp = self.player.hp, self.target.hp
            self.cast(0)
            self.tick(250)
            loss = enemy_hp - self.target.hp
            self.assertGreater(loss, 0)
            self.assertAlmostEqual(self.player.hp - hp, loss / 2, delta=D('.001'))
            self.tick(700)

    def test_fourth_hit_stuns_even_if_slow_expired(self):
        self.cast(1)
        self.cast(0)
        self.tick(1800)
        self.assertFalse(self.target.has_buff(318212, self.clock()))
        for slow in (318212, 318213):
            self.cast(0)
            self.tick(900)
            self.assertTrue(self.target.has_buff(slow, self.clock()))
            self.assertFalse(self.target.blocked('attack', self.clock()))
        self.cast(0)
        packets = self.tick(250)
        stuns = [struct.unpack('<IIIBII', body) for code, body in packets
                 if code == 1558 and struct.unpack_from('<I', body, 4)[0] == 318216]
        self.assertEqual(len(stuns), 1)
        self.assertEqual(stuns[0][-1], 1000)
        start = self.target.buff_started[318216]
        self.tick(start + 999 - self.clock())
        for action in ('move', 'attack'):
            self.assertTrue(self.target.blocked(action, self.clock()))
        self.tick(1)
        for action in ('move', 'attack'):
            self.assertFalse(self.target.blocked(action, self.clock()))
        self.assertFalse(self.player.e_hits)

    def test_hits_refresh_across_casts_and_restart_after_four(self):
        self.target.hp = self.target.max_hp = D(100000)
        self.cast(1)
        for expected, delay in [(1, 3500), (2, 4150), (3, 900), (4, 1200)]:
            if expected == 3:
                self.assertTrue(self.cast(1))
            self.cast(0)
            hit, = self.markers(self.tick(300))
            self.assertEqual(hit[3], expected)
            self.assertEqual(hit[-1], 1000 if expected == 4 else 4500)
            self.assertEqual(self.target.has_buff(318216, self.clock()), expected == 4)
            self.tick(delay - 300)
        self.cast(0)
        hit, = self.markers(self.tick(300))
        self.assertEqual(hit[3], 1)

    def test_mark_deadline_and_reconnect(self):
        from bangbang.persistence.battle_persistence import resume_packets
        self.cast(1)
        self.cast(0)
        self.tick(300)
        mark, = self.player.e_hits.values()
        self.tick(mark['end']-self.clock()-1)
        restored, = self.markers(resume_packets(self.arena))
        self.assertEqual(restored[-1], 1)
        self.clock.advance(1)  # A packet may arrive before the next update.
        self.assertFalse(self.markers(resume_packets(self.arena)))
        flight = dict(template=318211, raw=D(10), lifesteal=0, source_generation=self.player.generation)
        hit, = self.markers(self.player._basic_hit(flight, self.target, self.clock()))
        self.assertEqual(hit[3:], (1, self.player.id, 4500))
        self.tick(4500)
        self.assertFalse(self.player.e_hits)

    @staticmethod
    def markers(packets):
        return [struct.unpack('<IIIBII', body) for code, body in packets
                if code == 1558 and struct.unpack_from('<I', body, 4)[0] == 318215]

    def test_clone_path_and_visual_counters(self):
        for ident, pos in [(3, (880, 540)), (4, (720, 670)), (5, (1100, 540))]:
            self.arena.actors[ident] = type(self.target)(
                self.arena, ident, dict(self.target.info, object_id=ident, acct_id=1234+ident),
                self.target.camp, pos)
        actors = self.arena.actors
        outside = [actors[4].hp, actors[5].hp]
        self.cast(1)
        generation = self.player.generation
        for count in range(1, 5):
            hp = [actors[i].hp for i in (2,3)]
            self.cast(0)
            self.assertEqual(self.markers(self.tick(50)), [])
            for ident, delay in ((2, 190), (3, 240)):
                hits = self.markers(self.tick(delay))
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0][:-1], (ident, 318215, generation, count, self.player.id))
                self.assertGreater(hits[0][-1], 0)
                self.assertLess(actors[ident].hp, hp[ident-2])
                self.assertTrue(actors[ident].has_buff(318216 if count==4 else 318211+count, self.clock()))
            self.assertEqual(self.markers(self.tick(420)), [])
            self.assertEqual([actors[4].hp, actors[5].hp], outside)
        self.assertFalse(self.player.e_hits)

    def test_reconnect_restores_hits_until_target_respawns(self):
        from bangbang.persistence.battle_persistence import resume_packets
        self.cast(1)
        self.cast(0)
        self.tick(3000)
        restored, = self.markers(resume_packets(self.arena))
        self.assertEqual(restored[3], 1)
        self.assertLess(restored[-1], 2000)
        self.target.generation += 1
        self.tick(100)
        self.assertFalse(self.player.e_hits)
        self.assertFalse(self.markers(resume_packets(self.arena)))

    def test_marker_outlives_slow_and_clears_on_cleanse(self):
        self.cast(1)
        self.cast(0)
        first, = self.markers(self.tick(1800))
        self.assertGreater(first[-1], 1800)
        self.cast(0)
        second, = self.markers(self.tick(500))
        self.assertEqual(second[3], 2)
        reset, = self.markers(self.target.cleanse(self.clock()))
        self.assertEqual(reset, (*second[:3], 0, self.player.id, 0))
        self.tick(400)
        self.cast(0)
        third, = self.markers(self.tick(500))
        self.assertEqual(third[3], 1)

    def test_cleanse_resets_counter(self):
        self.cast(1)
        for _ in range(3):
            self.cast(0)
            self.tick(900)
        self.target.cleanse(self.clock())
        self.cast(0)
        self.tick(250)
        self.assertFalse(self.target.has_buff(318216, self.clock()))

    def test_piercing_counts_each_target_separately(self):
        other = type(self.target)(self.arena, 3, dict(self.target.info, object_id=3, acct_id=1235),
                                  self.target.camp, (780, 660))
        self.arena.actors[other.id] = other
        self.cast(1)
        for _ in range(4):
            self.cast(0)
            self.tick(900)
            other.position = (780, 540)
        self.assertTrue(self.target.has_buff(318216, self.clock()))
        self.assertFalse(other.has_buff(318216, self.clock()))
        self.assertTrue(other.has_buff(318214, self.clock()))

    def test_fourth_hit_respects_control_immunity(self):
        self.cast(1)
        for _ in range(3):
            self.cast(0)
            self.tick(900)
        self.target._buff(311313, self.clock(), duration=1000)
        self.cast(0)
        self.tick(250)
        self.assertFalse(self.target.has_buff(318216, self.clock()))
        self.assertFalse(self.player.e_hits)


if __name__ == '__main__':
    unittest.main()
