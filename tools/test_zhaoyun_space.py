import json
import random
import struct
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.collision import rect_contact
from bangbang.engine.combat_math import Shield, damage_amount
from bangbang.engine.headless import VirtualClock
from bangbang.engine.battle_recap import PACKET_ID
from bangbang.engine.viewers import for_viewer
from bangbang.gameplay.tanks.thuytinh import ThuyTinhActions


def scene_skills(packets):
    for message, body in packets:
        if message != 1564:
            continue
        moves, = struct.unpack_from('<H', body)
        offset = 2 + 12 * moves
        fires, = struct.unpack_from('<H', body, offset)
        offset += 2 + 22 * fires
        count, = struct.unpack_from('<H', body, offset)
        for index in range(count):
            yield struct.unpack_from('<IIIhhhhBB', body, offset + 2 + 22 * index)


class ZhaoYunTest(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=10000067, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=10000019, tank_level=1, name='Opponent', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player = self.arena.player
        self.player.position = (500, 540)
        self.target = self.arena.bot
        self.target.position = (740, 625)
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()  # Isolate measured damage from the map's automated turrets.
        self.addCleanup(map_tick.stop)

    def cast(self, x, y=540, *, slot=2, option=None):
        request = struct.pack('<IIBhh', self.arena.scene_id, 0, slot, x, y)
        if option is not None:
            request += bytes((option,))
        return self.arena.handle_for(self.player.id, 503, request)

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def begin_dash(self):
        self.cast(450)
        self.tick(300)
        return self.cast(980)

    def begin_drag(self, *, x=980):
        self.cast(450)
        self.tick(300)
        self.cast(0, 0, option=1)
        self.tick(220)
        return self.cast(x, option=3)

    def test_held_long_sat_drags_targets_to_the_landing_point(self):
        self.target.position = (740, 580)
        second = type(self.target)(self.arena, 3, dict(self.target.info, object_id=3, acct_id=1235),
                                   self.target.camp, (975, 560))
        self.arena.actors[second.id] = second
        packets = self.begin_drag()
        self.assertTrue(any(skill[7] == 2 for skill in scene_skills(packets)))
        expected_damage = self.skill_damage('5.1', self.clock())
        self.assertEqual(self.target.hp, self.target.max_hp)
        self.tick(320)
        x, y = self.target.position_at(self.clock())
        self.assertGreater(x, 740)
        self.assertLess(y, 580)
        self.assertEqual(second.position_at(self.clock()), (975, 560))
        self.assertEqual(second.hp, second.max_hp)
        self.tick(180)
        self.assertEqual(self.target.position_at(self.clock()), (980, 540))
        self.assertEqual(second.position_at(self.clock()), (980, 540))
        self.assertEqual(self.target.max_hp - self.target.hp, expected_damage)
        self.assertEqual(second.max_hp - second.hp, expected_damage)
        self.assertEqual(self.player.space_recast['stage'], 3)

    def test_drag_request_requires_a_press_and_an_active_long_sat_window(self):
        self.cast(450)
        self.tick(300)
        self.cast(980, option=3)
        self.assertIsNone(self.player.dash)
        self.cast(0, 0, option=1)
        self.tick(169)
        self.cast(980, option=3)
        self.assertIsNone(self.player.dash)
        self.tick(4532)
        self.cast(980, option=2)
        self.assertIsNone(self.player.dash)

    def test_quick_long_sat_still_pushes_forward_without_dragging(self):
        self.target.position = (740, 580)
        self.cast(450)
        self.tick(300)
        self.cast(0, 0, option=1)
        self.tick(100)
        expected_damage = self.skill_damage('5.1', self.clock())
        self.cast(980, option=2)
        self.tick(200)
        self.assertEqual(self.target.hp, self.target.max_hp)
        self.tick(400)
        self.assertEqual(self.target.position_at(self.clock()), (920, 580))
        self.assertEqual(self.target.max_hp - self.target.hp, expected_damage)

    def test_interrupted_long_sat_releases_carried_targets_at_the_stop(self):
        self.target.position = (740, 580)
        self.begin_drag()
        self.tick(320)
        before = self.target.position_at(self.clock())
        self.assertNotEqual(before, (740, 580))
        self.player.interrupt(self.clock())
        self.tick(300)
        self.assertEqual(self.target.position_at(self.clock()), before)
        self.assertIsNone(self.player.space_recast)

    def test_long_sat_drag_still_respects_crowd_control_immunity(self):
        self.target.position = (740, 580)
        self.begin_drag()
        with patch.object(self.target, 'cc_immune', return_value=True):
            self.tick(500)
        self.assertEqual(self.target.position_at(self.clock()), (740, 580))
        self.assertLess(self.target.hp, self.target.max_hp)

    def test_death_recap_keeps_recent_actual_hp_loss_and_applied_skill_control_private(self):
        self.target.info['human'] = True
        self.target.position = (740, 580)
        self.player.damage(0, self.clock(), target=self.target, resolved_damage=60)
        self.tick(10_001)
        self.begin_dash()
        self.tick(320)
        dash_damage = self.target.max_hp - 60 - self.target.hp
        self.assertGreater(dash_damage, 0)
        self.assertTrue(self.target.has_buff(342304, self.clock()))
        packets, _ = self.player.damage(0, self.clock(), target=self.target, resolved_damage=10_000)
        recap, = [json.loads(body) for mid, body in for_viewer(packets, self.target) if mid == PACKET_ID]
        self.assertNotIn(PACKET_ID, [mid for mid, _ in for_viewer(packets, self.player)])
        self.assertEqual(recap['total'], (self.target.max_hp - 60) * 1000)
        dash, = [row for row in recap['damage'] if row[3] == 342301]
        self.assertEqual(dash[6], 2)
        self.assertEqual(dash[9], dash_damage * 1000)
        root, = recap['control']
        self.assertEqual((root[3], root[9], root[10], root[11]), (342301, 342304, 36, 1000))

    def add_water_caster(self):
        info = dict(self.target.info, object_id=3, acct_id=1235, tank_id=10000079)
        caster = ThuyTinhActions(self.arena, 3, info, self.target.camp, (430, 540))
        self.arena.actors[caster.id] = caster
        return caster

    def test_e_has_one_charge_and_refills_after_3500_ms(self):
        self.assertEqual(self.player.e_count, 1)
        self.assertTrue(self.cast(860, slot=1))
        self.assertEqual(self.player.e_count, 0)
        self.assertEqual(self.player.e_next_charge, self.clock() + 3500)
        self.tick(3499)
        self.assertEqual(self.cast(500, slot=1), [])
        self.tick(1)
        self.assertEqual(self.player.e_count, 1)
        self.assertEqual(self.player.e_next_charge, 0)
        self.assertTrue(self.cast(500, slot=1))

    def test_r_refunds_e_once_per_target_even_when_all_five_stabs_hit(self):
        self.target.position = (1000, 540)
        second = type(self.target)(self.arena, 3, dict(self.target.info, object_id=3, acct_id=1235),
                                   self.target.camp, (980, 580))
        self.arena.actors[second.id] = second
        self.cast(860, slot=1)
        original = self.player.e_next_charge
        self.tick(600)
        self.cast(1070, slot=10)
        packets = self.tick(200)
        self.assertEqual(self.player.e_next_charge, original - 600)
        self.assertIn(self.player._cooldown(1), packets)
        first_hp, second_hp = self.target.hp, second.hp
        self.tick(800)
        self.assertLess(self.target.hp, first_hp)
        self.assertLess(second.hp, second_hp)
        self.assertEqual(self.player.e_next_charge, original - 600)

    def test_r_refills_e_immediately_if_refund_reaches_zero(self):
        self.target.position = (1000, 540)
        self.cast(860, slot=1)
        self.tick(3099)
        self.cast(1070, slot=10)
        packets = self.tick(200)
        self.assertEqual(self.player.e_count, 1)
        self.assertEqual(self.player.e_next_charge, 0)
        self.assertIn(self.player._cooldown(1), packets)

    def test_r_hit_absorbed_by_shield_still_refunds_e(self):
        self.target.position = (1000, 540)
        self.target.shields = (Shield(shield_id='347331', school='all', remaining=Decimal(1000),
                                      expires_ms=self.clock() + 5000),)
        self.cast(860, slot=1)
        original = self.player.e_next_charge
        self.tick(600)
        self.cast(1070, slot=10)
        self.tick(200)
        self.assertEqual(self.target.hp, self.target.max_hp)
        self.assertEqual(self.player.e_next_charge, original - 300)

    def test_r_miss_does_not_refund_e(self):
        self.cast(860, slot=1)
        original = self.player.e_next_charge
        self.tick(600)
        self.cast(1070, slot=10)
        self.tick(1000)
        self.assertEqual(self.player.e_next_charge, original)

    def test_e_honors_the_new_cap_for_existing_charge_state(self):
        self.player.e_count = 2  # Checkpoints can contain the old maximum.
        _, cooldown = self.player._cooldown(1)
        self.assertEqual(struct.unpack_from('<IBb', cooldown), (342201, 1, 1))
        self.assertTrue(self.cast(860, slot=1))
        self.assertEqual(self.player.e_count, 0)

    def test_passive_keeps_base_lifesteal_without_stacks(self):
        now = self.clock()
        self.target.damage(100, now, target=self.player, school='true')
        self.assertFalse(self.player.has_buff(342102, now))
        self.assertFalse(self.player.has_buff(342103, now))
        for basic in (True, False):
            with self.subTest(basic=basic):
                self.player.hp = Decimal('1000')
                self.player.damage(100, now, target=self.target, basic=basic,
                                   resolved_damage=100, crystal_vamp=False)
                self.assertEqual(self.player.hp, Decimal('1050'))

    def test_low_hp_heal_uses_the_stronger_threshold_and_one_cooldown(self):
        now = self.clock()
        maximum = self.player.max_hp
        threshold = maximum * Decimal('.15')
        self.target.damage(0, now, target=self.player, resolved_damage=maximum - threshold)
        self.assertEqual(self.player.hp, threshold)
        self.target.damage(0, now, target=self.player, resolved_damage=1)
        self.assertEqual(self.player.hp, threshold - 1 + maximum * Decimal('.03'))
        self.assertEqual(self.player.low_hp_heal_ready_at, now + 20_000)

        low = maximum * Decimal('.09')
        self.target.damage(0, now + 19_999, target=self.player, resolved_damage=self.player.hp - low)
        self.assertEqual(self.player.hp, low)
        self.player.update(now + 20_000)
        self.assertEqual(self.player.hp, low + maximum * Decimal('.05'))
        self.assertEqual(self.player.low_hp_heal_ready_at, now + 40_000)

    def test_low_hp_heal_follows_guard_on_a_lethal_hit(self):
        now = self.clock()
        self.target.damage(0, now, target=self.player, resolved_damage=10000)
        self.assertLess(now, self.player.guard_until)
        self.assertEqual(self.player.hp, 1 + self.player.max_hp * Decimal('.05'))

    def test_missing_health_scales_damage_reduction_and_both_armors(self):
        now = self.clock()
        armor_keys = ('iArmor', 'iEgArmor')
        full_armor = {key: self.player.combat_stat(key, now) for key in armor_keys}
        self.player.hp = self.player.max_hp / 2
        for key in armor_keys:
            self.assertEqual(self.player.combat_stat(key, now), full_armor[key] * Decimal('1.125'))
        for school in ('physical', 'energy', 'true'):
            with self.subTest(school=school):
                before = self.player.hp = self.player.max_hp / 2
                self.target.damage(100, now, target=self.player, school=school, ignore_armor=True)
                self.assertEqual(before - self.player.hp, Decimal('80'))

    def test_guard_triggers_strictly_below_ten_percent_and_expires(self):
        now = self.clock()
        self.player.low_hp_heal_ready_at = now + 60_000
        threshold = self.player.max_hp / 10
        self.target.damage(0, now, target=self.player, resolved_damage=self.player.hp - threshold)
        self.assertEqual(self.player.hp, threshold)
        self.assertGreaterEqual(now, self.player.guard_until)
        packets, _ = self.target.damage(0, now, target=self.player, resolved_damage=1)
        self.assertLess(now, self.player.guard_until)
        self.assertEqual(self.player.guard_until, now + 2000)
        self.assertNotIn(342104, [  # Guard stays server-side.
            template for msg, body in packets if msg == 1558
            for _, template, _, _, _, _ in [struct.unpack('<IIIBII', body)]
        ])
        self.target.damage(0, now + 1999, target=self.player, resolved_damage=self.player.max_hp)
        self.assertEqual(self.player.hp, 1)
        self.target.damage(0, now + 2000, target=self.player, resolved_damage=self.player.max_hp)
        self.assertEqual(self.player.hp, 0)

    def test_guard_rearms_after_45_seconds_in_the_same_life(self):
        now = self.clock()
        self.player.low_hp_heal_ready_at = now + 60_000
        self.target.damage(0, now, target=self.player, resolved_damage=10000)
        self.assertEqual(self.player.hp, 1)
        self.player.commit_hp(self.player.max_hp, now+3000)

        self.target.damage(0, now+44999, target=self.player, resolved_damage=self.player.hp-2)
        self.assertEqual(self.player.hp, 2)
        self.assertGreaterEqual(now+44999, self.player.guard_until)
        self.target.damage(0, now+45000, target=self.player, resolved_damage=10000)
        self.assertEqual(self.player.hp, 1)
        self.assertLess(now+45000, self.player.guard_until)

    def test_guard_cooldown_persists_through_respawn(self):
        now = self.clock()
        self.target.damage(0, now, target=self.player, resolved_damage=10000)
        self.assertEqual(self.player.hp, 1 + self.player.max_hp * Decimal('.05'))
        self.assertLess(now, self.player.guard_until)
        self.tick(3000)
        self.target.damage(0, self.clock(), target=self.player, resolved_damage=10000)
        self.assertFalse(self.player.alive)
        self.tick(self.player.respawn_at - self.clock())
        self.assertTrue(self.player.alive)
        self.assertEqual(self.player.low_hp_heal_ready_at, now + 20_000)
        self.tick(2000)  # Wait for the respawn safety window.
        self.target.damage(0, self.clock(), target=self.player, resolved_damage=10000)
        self.assertFalse(self.player.alive)

    def test_dragon_starts_with_motion_and_stops_at_landing(self):
        packets = self.begin_dash()
        self.assertEqual(list(scene_skills(packets)), [(1, 0, 342301, 500, 540, 980, 540, 2, 1)])
        move = self.player._move_event((980, 540), 960, 3)
        self.assertTrue(any(body[2:14] == move for msg, body in packets if msg == 1564))
        applied_buffs = {struct.unpack_from('<I', body, 4)[0] for msg, body in packets if msg == 1558}
        self.assertNotIn(342211, applied_buffs)
        landing = self.tick(500)
        self.assertEqual(list(scene_skills(landing)), [])
        self.assertIn((1583, struct.pack('<II', 1, 342301)), landing)
        self.assertIsNone(self.player.motion)

    def test_third_cast_is_locked_until_the_dash_lands(self):
        self.begin_dash()
        self.tick(499)
        self.assertEqual(list(scene_skills(self.cast(500))), [])
        self.tick(1)
        self.assertEqual([skill[7] for skill in scene_skills(self.cast(500))], [1])

    def test_third_cast_stays_available_for_three_seconds_from_landing(self):
        self.begin_dash()
        self.tick(500 + 3000)
        self.assertEqual([skill[7] for skill in scene_skills(self.cast(500))], [1])

    def test_third_cast_expires_after_three_seconds_from_landing(self):
        first_cast_time = self.clock()
        self.begin_dash()
        self.tick(500 + 3001)
        self.assertEqual(list(scene_skills(self.cast(500))), [])
        self.assertEqual(self.player.cooldowns[2], first_cast_time + 20000)

    def test_long_sat_damages_roots_and_pushes_once_on_contact(self):
        self.target.position = (740, 580)
        self.begin_dash()
        self.tick(240)
        self.assertEqual(self.target.hp, Decimal('2200'))
        now = self.clock()
        expected = self.skill_damage('5.1', now)
        packets = self.tick(20)
        self.assertIsNotNone(self.player.motion)
        self.assertEqual(self.target.hp, Decimal('2200') - expected)
        self.assertTrue(self.target.has_buff(342304, self.clock()))
        self.assertEqual(self.target.motion[:2], ((740, 580), (920, 580)))
        self.assertEqual(self.target.motion_kind, 1)
        push = self.player._move_event((920, 580), 600, 1, self.target.id)
        self.assertTrue(any(body[2:14] == push for msg, body in packets if msg == 1564))
        self.tick(300)
        self.assertEqual(self.target.position_at(self.clock()), (920, 580))
        self.assertEqual(self.target.hp, Decimal('2200') - expected)

    def test_basic_attack_still_uses_unmodified_attack(self):
        self.target.position = (600, 540)
        now = self.clock()
        expected = damage_amount(self.player.combat_stat('iAttack', now),
                                 school='physical', armor=self.target.combat_stat('iArmor', now),
                                 penetration_flat=self.player.combat_stat('iCentesis', now))
        before = self.target.hp
        self.cast(860, slot=0)
        self.tick(500)
        self.assertEqual(before - self.target.hp, expected)

    def skill_damage(self, ratio, now):
        return damage_amount(self.player.combat_stat('iAttack', now) * Decimal(ratio),
                             school='physical', armor=self.target.combat_stat('iArmor', now),
                             penetration_flat=self.player.combat_stat('iCentesis', now),
                             penetration_pct=Decimal('.2'))

    def test_long_sat_immunity_prevents_root_and_knockback(self):
        self.target.position = (740, 580)
        self.begin_dash()
        with patch.object(self.target, 'cc_immune', return_value=True):
            self.tick(300)
        self.assertLess(self.target.hp, self.target.max_hp)
        self.assertFalse(self.target.has_buff(342304, self.clock()))
        self.assertEqual(self.target.position_at(self.clock()), (740, 580))

    def test_long_sat_push_supersedes_long_dinh_pull_only_for_targets_hit(self):
        self.target.position = (740, 580)
        missed = type(self.target)(self.arena, 3, dict(self.target.info, object_id=3, acct_id=1235),
                                   self.target.camp, (670, 450))
        self.arena.actors[missed.id] = missed
        self.cast(980)
        self.tick(300)
        self.assertTrue(self.target.has_buff(342304, self.clock()))
        self.assertTrue(missed.has_buff(342304, self.clock()))

        self.cast(980, 560)
        self.tick(500)
        pushed = self.target.position_at(self.clock())
        self.assertGreater(pushed[0], 740)
        self.assertEqual(missed.position_at(self.clock()), (670, 450))
        self.tick(300)
        settled = self.target.position_at(self.clock())
        self.assertGreaterEqual(settled[0], pushed[0])
        self.assertEqual(missed.position_at(self.clock()), (740, 540))
        self.tick(1000)
        self.assertEqual(self.target.position_at(self.clock()), settled)

    def test_long_sat_push_cannot_enter_a_wall(self):
        self.begin_dash()
        self.tick(600)
        self.assertTrue(self.target.has_buff(342304, self.clock()))
        self.assertEqual(self.target.position_at(self.clock()), (740, 625))

    def test_long_dinh_and_long_khi_use_half_long_sat_damage_with_penetration(self):
        self.target.position = (665, 540)
        before = self.target.hp
        expected = self.skill_damage('2.55', self.clock())
        self.cast(980)
        self.tick(100)
        self.assertEqual(before - self.target.hp, expected)

        self.target.position = (740, 625)
        self.tick(200)
        self.cast(980)
        self.tick(500)
        before = self.target.hp
        self.cast(500)
        self.tick(100)
        self.assertEqual(before - self.target.hp, expected)

    def test_e_uses_penetration_with_a_shorter_push(self):
        self.target.position = (600, 540)
        before = self.target.hp
        expected = self.skill_damage('2.163', self.clock())
        self.cast(860, slot=1)
        self.tick(250)
        self.assertEqual(before - self.target.hp, expected)
        self.assertEqual(self.target.position_at(self.clock()), (672, 540))

    def test_r_uses_penetration_on_each_hit(self):
        self.target.position = (650, 540)
        before = self.target.hp
        expected = self.skill_damage('.525', self.clock())
        self.cast(980, slot=10)
        self.tick(1000)
        self.assertEqual(before - self.target.hp, expected * 5)

    def test_interrupt_clears_the_dragon_and_cancels_unreached_hits(self):
        self.begin_dash()
        self.tick(80)
        packets = self.player.interrupt(self.clock())
        self.assertIn((1583, struct.pack('<II', 1, 342301)), packets)
        self.tick(400)
        self.assertEqual(self.target.hp, Decimal('2200'))

    def test_e_crosses_terrain_and_hits_on_the_far_side(self):
        start, landing = (744, 600), (1104, 600)
        self.assertIsNotNone(self.arena.geometry.wall_contact(start, landing, 35.999))
        self.player.position = start
        self.target.position = (1070, 600)
        self.cast(*landing, slot=1)
        self.tick(600)
        self.assertEqual(self.player.position, landing)
        self.assertLess(self.target.hp, self.target.max_hp)

    def test_e_crosses_existing_skill_wall_and_resists_root_only_during_dash(self):
        wall = self.add_water_caster()
        wall._create_wall(wall.position, (650, 540), Decimal(0), self.clock())
        self.target.position = (790, 540)
        self.assertIsNotNone(rect_contact((500, 540), (860, 540), self.arena.water_rects(self.clock())))
        self.cast(860, slot=1)
        self.tick(100)
        self.target._buff(342304, self.clock(), self.player.id)
        self.assertFalse(self.player.has_buff(342304, self.clock()))
        self.assertEqual(self.player.motion[1], (860, 540))
        self.tick(500)
        self.assertEqual(self.player.position, (860, 540))
        self.assertLess(self.target.hp, self.target.max_hp)
        self.target._buff(342304, self.clock(), self.player.id)
        self.assertTrue(self.player.has_buff(342304, self.clock()))

    def test_long_sat_crosses_skill_wall_created_mid_dash_and_still_takes_damage(self):
        wall = self.add_water_caster()
        self.begin_dash()
        self.tick(60)
        motion = self.player.motion
        position = self.player.position_at(self.clock())
        before = self.player.hp
        wall._create_wall(wall.position, (600, 540), Decimal(0), self.clock())
        self.assertIsNotNone(rect_contact(position, position, self.arena.water_rects(self.clock()), 35.999))
        self.target._buff(342304, self.clock(), self.player.id)
        self.target.damage(100, self.clock(), target=self.player, resolved_damage=100)
        self.assertEqual(self.player.hp, before - 100)
        self.assertEqual(self.player.motion, motion)
        self.assertFalse(self.player.has_buff(342304, self.clock()))
        self.tick(440)
        self.assertEqual(self.player.position, (980, 540))
        self.assertEqual(self.player.space_recast['until'], self.clock() + 3000)

    def test_long_sat_lands_at_safe_edge_if_skill_wall_covers_landing(self):
        wall = self.add_water_caster()
        self.begin_dash()
        self.tick(20)
        wall._create_wall(wall.position, (980, 540), Decimal(0), self.clock())
        self.tick(480)
        self.assertEqual(self.player.position, (908, 540))
        self.assertTrue(self.arena.geometry.has_walk_exit(self.player.position, self.arena.water_rects(self.clock())))
        self.assertIsNone(self.player.motion)


if __name__ == '__main__':
    unittest.main()
