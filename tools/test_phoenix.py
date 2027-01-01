"""Phoenix: combat checks through the standard arena input and buff paths."""
import struct
import unittest
from unittest.mock import patch

from tools.test_kakashi_copied_p5 import D, P5Base, PLAYER
from bangbang.persistence.template_repo import table_row

X, Y = PLAYER


class PhoenixEggTest(P5Base):
    def setUp(self):
        super().setUp()
        # The Gundam dummy's range passive has its own test and is never copied.
        self.enterContext(patch('bangbang.gameplay.tanks.gundam.range_damage_multiplier', return_value=D(1)))

    def test_egg_keeps_hp_and_reduces_true_damage_by_25_percent_and_other_damage_by_70(self):
        for copy in (False, True):
            with self.subTest(copy=copy):
                arena, clock, actor, enemy, slot = self.make(59, 2, copy=copy, dist=500)
                self.assertTrue(self.cast(arena, slot, X + 200))
                self.assertEqual(actor.hp, D(6000))
                self.assertEqual(actor.shields[0].remaining, D(3600))
                self.step(arena, clock, 120)
                for school, loss in [('physical', 300), ('energy', 300), ('true', 750)]:
                    before = actor.shields[0].remaining
                    enemy.damage(D(1000), clock(), target=actor, school=school, ignore_armor=True)
                    self.assertEqual(before - actor.shields[0].remaining, D(loss), school)
                self.step(arena, clock, 2380)
                self.assertFalse(actor.shields)
                self.assertEqual(actor.hp, actor.max_hp)

    def test_shield_floor_can_save_one_hp_but_true_damage_still_kills(self):
        for health, shield, damage, survives in (
                (1, 2500, 2501, True), (1, 2500, 3329, True), (1, 2500, 3340, False),
                (5000, 3000, 3340, True), (10000, 6000, 3340, True)):
            with self.subTest(hp=health, damage=damage):
                arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=500)
                actor.commit_hp(D(health), clock())
                self.assertTrue(self.cast(arena, slot, X + 200))
                self.assertEqual(actor.hp, health)
                self.assertEqual(actor.shields[0].remaining, shield)
                enemy.damage(D(damage), clock(), target=actor, school='true')
                self.assertEqual(actor.alive, survives)
                if survives:
                    self.assertEqual(actor.shields[0].remaining, shield - damage * D('.75'))
                    self.step(arena, clock, 2500)
                    self.assertEqual(actor.hp, actor.max_hp)
                    self.assertTrue(actor.has_buff(334333, clock()))
                else:
                    self.assertIsNone(actor.egg)
                    self.assertFalse(actor.shields)
                    self.step(arena, clock, 2500)
                    self.assertFalse(actor.has_buff(334333, clock()))

    def test_quan_vu_can_execute_a_low_egg_but_not_one_cast_at_half_hp(self):
        for hp in (1, 2499, 2500, 5000):
            with self.subTest(hp=hp):
                arena, clock, actor, _, slot = self.make(59, 2, copy=False, extra_bots=(10000056,))
                quan = arena.actors[3]
                quan.position, quan.motion = (X + 100, Y), None
                quan.cooldowns[2] = 0
                actor.commit_hp(D(hp), clock())
                self.assertTrue(self.cast(arena, slot, X + 200))
                self.assertTrue(quan.cast(2, quan.position, actor.position, actor.id, clock()))
                self.assertEqual(actor.alive, hp >= 2500)
                if hp < 2500:
                    self.assertIsNone(actor.egg)
                    self.assertFalse(actor.shields)

    def test_nearby_enemy_debuff_cannot_reduce_true_damage_twice(self):
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=140)
        arena.actors = {1: actor, 2: enemy}
        actor.commit_hp(D(1), clock())
        self.assertTrue(self.cast(arena, slot, X + 200))
        self.step(arena, clock, 500)
        self.assertTrue(enemy.has_buff(334313, clock()))
        enemy.damage(D(400), clock(), target=actor, school='true')
        self.assertEqual(actor.shields[0].remaining, D(2200))

    def test_repeated_normal_hits_can_break_the_egg_and_kill(self):
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=500)
        actor.commit_hp(D(1), clock())
        self.assertTrue(self.cast(arena, slot, X + 200))
        for school in ('energy', 'physical') * 2:
            enemy.damage(D(3000), clock(), target=actor, school=school)
            self.assertTrue(actor.alive)
        enemy.damage(D(3000), clock(), target=actor, school='physical')
        self.assertFalse(actor.alive)
        self.assertIsNone(actor.egg)

    def test_egg_defense_ends_as_soon_as_shield_breaks(self):
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=500)
        before = actor.combat_stat('iArmor', clock())
        self.assertTrue(self.cast(arena, slot, X + 200))
        self.step(arena, clock, 120)
        enemy.damage(D(5200), clock(), target=actor, school='true')
        self.assertTrue(actor.alive)
        self.assertEqual(actor.hp, D(5700))
        self.assertIsNone(actor.egg)
        self.assertEqual(actor.combat_stat('iArmor', clock()), before)
        enemy.damage(D(1000), clock(), target=actor, school='true')
        self.assertEqual(actor.hp, D(4700))
        self.step(arena, clock, 2500)
        self.assertEqual(actor.hp, D(4700))

    def test_armor_and_damage_reduction_still_obey_shared_cap(self):
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=500)
        self.assertTrue(self.cast(arena, slot, X + 200))
        self.step(arena, clock, 200)
        for school in ('physical', 'energy'):
            before = actor.shields[0].remaining
            enemy.damage(D(1000), clock(), target=actor, school=school)
            self.assertEqual(before - actor.shields[0].remaining, D(200))

    def test_both_armor_bonuses_expire_on_rebirth_including_for_copied_space(self):
        for copy in (False, True):
            with self.subTest(copy=copy):
                arena, clock, actor, enemy, slot = self.make(59, 2, copy=copy, dist=500)
                actor.stats.update(iArmor='100', iEgArmor='200')
                self.assertTrue(self.cast(arena, slot, X + 200))
                for elapsed in (0, 2499):
                    self.step(arena, clock, elapsed)
                    self.assertEqual(actor.combat_stat('iArmor', clock()), D(270))
                    self.assertEqual(actor.combat_stat('iEgArmor', clock()), D(540))
                self.step(arena, clock, 1)
                self.assertEqual(actor.combat_stat('iArmor', clock()), D(100))
                self.assertEqual(actor.combat_stat('iEgArmor', clock()), D(200))

    def test_damage_at_exact_2500ms_does_not_falsely_expire_egg_shield(self):
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=500)
        actor.commit_hp(D(1000), clock())
        self.assertTrue(self.cast(arena, slot, X + 200))
        self.step(arena, clock, 2480)
        # Advance to exact 2500 ms and deliver a small hit right before the final egg tick runs.
        now = clock.advance(20)
        enemy.damage(D(100), now, target=actor, school='true')
        self.assertTrue(any(s.shield_id == '334304' and s.remaining > 0 for s in actor.shields))
        arena.tick(now)
        self.assertEqual(actor.hp, actor.max_hp)
        self.assertTrue(actor.has_buff(334333, clock()))
        self.assertFalse(actor.shields)
        self.assertIsNone(actor.egg)

    def test_blocked_egg_shield_from_hikari_or_cap_still_rebirths_when_alive(self):
        # (a) Hikari E (382213) blocks adding shield 334304
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=140)
        actor.commit_hp(D(2000), clock())
        enemy._buff(382213, clock(), actor.id, duration=3000)
        self.assertTrue(self.cast(arena, slot, X + 200))
        self.assertFalse(any(s.shield_id == '334304' for s in actor.shields))
        actor.cooldowns[1] = actor.cooldowns[10] = clock() + 10000
        self.step(arena, clock, 2500)
        self.assertEqual(actor.hp, actor.max_hp)
        self.assertTrue(actor.has_buff(334333, clock()))
        self.assertLessEqual(actor.cooldowns[1], clock())
        self.assertLessEqual(actor.cooldowns[10], clock())
        self.assertTrue(enemy.has_buff(334332, clock()))

        # (b) Existing full 100% max_hp shield causes cap_shield_amount to return 0
        arena, clock, actor, enemy, slot = self.make(59, 2, copy=False, dist=140)
        actor.add_shield(359201, actor.max_hp, clock(), duration=5000)
        actor.commit_hp(D(2000), clock())
        self.assertTrue(self.cast(arena, slot, X + 200))
        self.assertFalse(any(s.shield_id == '334304' for s in actor.shields))
        self.step(arena, clock, 2500)
        self.assertEqual(actor.hp, actor.max_hp)
        self.assertTrue(actor.has_buff(334333, clock()))

    def test_rebirth_restores_full_hp_even_after_heal_window_exhausted_and_wounds(self):
        for copy in (False, True):
            with self.subTest(copy=copy):
                arena, clock, actor, enemy, slot = self.make(59, 2, copy=copy, dist=500)
                actor.commit_hp(D(1), clock())
                actor.heal_window = [(clock(), actor.max_hp * D('.7'))]
                enemy._buff(334111, clock(), actor.id, duration=5000, stacks=4)
                self.assertTrue(self.cast(arena, slot, X + 200))
                self.step(arena, clock, 2500)
                self.assertEqual(actor.hp, actor.max_hp)
                self.assertTrue(actor.has_buff(334333, clock()))


class PhoenixBurnTest(P5Base):
    def setUp(self):
        self.arena, self.clock, self.actor, self.enemy, self.slot = self.make(59, 1, copy=False, dist=216)
        self.arena.actors = {1: self.actor, 2: self.enemy}
        self.actor.stats.update(iAttack='1000', iEgAtk='1700')
        self.enemy.stats.update(iEgArmor='0', iArmor='0')
        self.enemy.max_hp = self.enemy.hp = D(10000)

    def advance(self, ms):
        self.step(self.arena, self.clock, ms)

    def assert_remaining(self, ms):
        for buff in (334111, 334112):
            self.assertEqual(self.enemy.active_buffs[self.enemy.id, buff][1] - self.clock(), ms)

    def test_r_burn_scales_with_physical_attack_and_target_max_hp(self):
        self.enemy.position = (X + 140, Y)
        self.enemy.hp = D(5000)
        self.assertTrue(self.cast(self.arena, 10, X + 140))
        after_r = self.enemy.hp
        self.assertEqual(5000 - after_r, 3638)  # R still uses 214% energy attack.
        self.assert_remaining(2000)
        self.advance(999)
        self.assertEqual(self.enemy.hp, after_r)
        self.advance(1)
        self.assertEqual(after_r - self.enemy.hp, 80)  # 1000 * 3% + 10000 * 0.5%
        self.advance(1000)
        self.assertEqual(after_r - self.enemy.hp, 160)
        self.assertFalse(self.enemy.has_buff(334111, self.clock()))
        self.assertFalse(self.enemy.has_buff(334112, self.clock()))
        self.advance(1000)
        self.assertEqual(after_r - self.enemy.hp, 160)

    def test_trail_refreshes_two_seconds_and_never_counts_as_another_dash(self):
        self.enemy.position = (X + 216, Y + 130)
        self.assertTrue(self.cast(self.arena, 1, X + 432))
        self.advance(750)
        self.enemy.position = (X + 86, Y)
        self.advance(394)
        self.assert_remaining(2000)
        self.advance(1000)
        self.assert_remaining(2000)
        self.advance(1000)
        self.assert_remaining(2000)
        self.enemy.position = (X + 216, Y + 130)
        self.advance(1999)
        self.assert_remaining(1)
        self.advance(1)
        self.assertFalse(self.enemy.has_buff(334111, self.clock()))

    def test_four_direct_dashes_keep_one_burn_clock_and_upgrade_damage(self):
        self.actor.stats.update(iEgAtk='100')
        for index, dest in enumerate((X + 432, X, X + 432, X)):
            self.assertTrue(self.cast(self.arena, 1, dest))
            self.advance(260)
            self.assert_remaining(2000 if index == 0 else 4000)
            self.advance(460)
        self.enemy.position = (X + 216, Y + 140)
        self.assert_remaining(3540)
        before = self.enemy.hp
        self.advance(3540)
        self.assertEqual(before - self.enemy.hp, 4 * 130)
        self.assertFalse(self.enemy.has_buff(334111, self.clock()))
        self.advance(1000)
        self.assertEqual(before - self.enemy.hp, 4 * 130)

    def test_trail_does_not_shorten_an_extended_burn_or_prime_a_first_dash(self):
        self.actor._burn(self.enemy, self.clock())
        self.advance(450)
        self.actor._burn(self.enemy, self.clock(), step=1)
        self.assert_remaining(2000)
        self.advance(820)
        self.actor._burn(self.enemy, self.clock(), step=2)
        self.assert_remaining(4000)
        self.advance(1100)
        self.actor._burn(self.enemy, self.clock())
        self.assert_remaining(2900)
        self.advance(1800)
        self.actor._burn(self.enemy, self.clock())
        self.assert_remaining(2000)

    def test_burn_upgrades_by_dash_number_and_keeps_physical_scaling(self):
        for step, damage in enumerate((80, 80, 130, 130, 130, 130), 1):
            with self.subTest(step=step):
                before = self.enemy.hp
                self.actor._burn(self.enemy, self.clock(), step=step)
                self.assert_remaining(2000 if step == 1 else 4000)
                self.advance(1000)
                self.assertEqual(before - self.enemy.hp, damage)

    def test_fourth_hit_debuff_uses_strongest_wound_and_expires_with_burn(self):
        self.enemy.stats.update(iArmor='150', iEgArmor='200')
        self.enemy.hp = D(3000)
        def check(physical, energy, healing):
            now = self.clock()
            self.assertEqual(self.enemy.combat_stat('iArmor', now), physical)
            self.assertEqual(self.enemy.combat_stat('iEgArmor', now), energy)
            before = self.enemy.hp
            self.enemy.restore_hp(D(1000), now)
            self.assertEqual(self.enemy.hp - before, healing)
        self.actor._burn(self.enemy, self.clock(), step=3)
        check(150, 200, 700)
        self.actor._burn(self.enemy, self.clock(), step=4)
        check(120, 160, 500)
        self.advance(1100)
        self.actor._burn(self.enemy, self.clock())
        self.assert_remaining(2900)
        check(120, 160, 500)
        self.advance(2899)
        check(120, 160, 500)
        self.advance(1)
        check(150, 200, 1000)

    def test_cleansing_strong_burn_removes_armor_penalty_and_resets_trail(self):
        self.enemy.stats.update(iArmor='100', iEgArmor='100')
        self.actor._burn(self.enemy, self.clock(), step=6)
        self.advance(500)
        self.enemy.remove_buff(334111, self.clock())
        self.assertEqual(self.enemy.combat_stat('iArmor', self.clock()), 100)
        self.assertEqual(self.enemy.combat_stat('iEgArmor', self.clock()), 100)
        self.enemy.stats['iEgArmor'] = '0'  # Isolate raw burn damage from mitigation.
        self.actor._burn(self.enemy, self.clock())
        self.assert_remaining(2000)
        self.advance(1000)
        self.assertEqual(self.enemy.hp, 9920)

    def test_refresh_between_last_tick_and_expiry_keeps_the_same_damage_clock(self):
        self.actor._burn(self.enemy, self.clock())
        self.advance(450)
        self.actor._burn(self.enemy, self.clock())
        self.advance(1800)
        self.assertEqual(self.enemy.hp, 9840)
        self.actor._burn(self.enemy, self.clock())
        self.advance(1750)
        self.assertEqual(self.enemy.hp, 9680)
        self.advance(1000)
        self.assertEqual(self.enemy.hp, 9680)

    def test_cleanse_cancels_old_ticks_and_resets_the_dash_streak(self):
        self.actor._burn(self.enemy, self.clock(), step=1)
        self.advance(500)
        self.enemy.remove_buff(334111, self.clock())
        self.actor._burn(self.enemy, self.clock(), step=1)
        self.assert_remaining(2000)
        self.advance(500)
        self.assertEqual(self.enemy.hp, 10000)
        self.advance(1500)
        self.assertEqual(self.enemy.hp, 9840)


class PhoenixDashTest(P5Base):
    def setUp(self):
        self.arena, self.clock, self.actor, self.enemy, self.slot = self.make(59, 1, copy=False, dist=216)
        self.arena.actors = {1: self.actor, 2: self.enemy}

    def dash(self, direction):
        self.assertTrue(self.cast(self.arena, 1, X + (432 if direction > 0 else 0)))
        self.step(self.arena, self.clock, 720)

    def test_dash_counter_uses_actual_launches_not_requests_hits_or_trails(self):
        template = table_row('BuffTemplate_table.xml', nBuffId=334233)
        self.assertEqual((template['iPersistTime'], template['iStackCount']), ('3000', '6'))
        for copy in (False, True):
            with self.subTest(copy=copy):
                arena, clock, actor, _, slot = self.make(59, 1, copy=copy, dist=216)
                self.assertFalse(actor.has_buff(334233, clock()))
                for step in range(1, 7):
                    packets = self.cast(arena, slot, X + 432 if step % 2 else X)
                    updates = [struct.unpack('<IIIBII', data) for code, data in packets if code == 1558]
                    counter = [row for row in updates if row[1] == 334233]
                    self.assertEqual(len(counter), 1)
                    owner, _, ident, count, source, duration = counter[0]
                    self.assertEqual((owner, count, source, duration), (1, step, 1, 3000))
                    self.assertEqual(actor.active_buffs[1, 334233], (ident, clock() + 3000))
                    self.step(arena, clock, 200)
                    self.cast(arena, slot, X + 300, Y + 100)
                    self.step(arena, clock, 520)
                    self.assertEqual(actor.buff_stacks[334233], step)
                self.step(arena, clock, 2279)
                self.assertEqual(actor.buff_stacks[334233], 6)
                self.step(arena, clock, 1)
                self.assertFalse(actor.has_buff(334233, clock()))
                self.assertNotIn(334233, actor.buff_stacks)

    def test_flight_bonus_scales_on_actual_launch_and_expires_with_counter(self):
        for copy in (False, True):
            with self.subTest(copy=copy):
                arena, clock, actor, enemy, slot = self.make(59, 1, copy=copy, dist=216)
                for step in range(1, 7):
                    self.assertTrue(self.cast(arena, slot, X + 432 if step % 2 else X))
                    now = clock()
                    self.assertEqual(actor.bonus_lifesteal(enemy, now), D('.05') * step)
                    before, hp = actor.hp, enemy.hp
                    self.step(arena, clock, 300)
                    if step == 1:
                        self.assertLess(enemy.hp, hp)
                        self.assertAlmostEqual(actor.hp - before, (hp - enemy.hp) * D('.05'), delta=D(1))
                    self.step(arena, clock, 420)
                self.assertEqual(actor.bonus_lifesteal(enemy, now + 2999), D('.30'))
                self.assertEqual(actor.bonus_lifesteal(enemy, now + 3000), 0)
                enemy._buff(334332, now + 3000, actor.id, duration=1000)
                self.assertEqual(actor.active_buffs[actor.id, 334332][1], now + 4000)

    def test_flight_bonus_shortens_hostile_cc_only_and_drains_real_hp_damage(self):
        for copy in (False, True):
            arena, clock, actor, enemy, _ = self.make(59, 1, copy=copy)
            now = clock()
            for step in range(1, 7):
                actor._buff(334233, now, stacks=step)
                for effect in (334332, 334411, 334412):  # Stun, silence, slow.
                    enemy._buff(effect, now, actor.id, duration=1000)
                    self.assertEqual(actor.active_buffs[actor.id, effect][1] - now, 1000 - step * 50)
                before, hp = actor.hp, enemy.hp
                actor.damage(D(1000), now, target=enemy, school='energy', ignore_armor=True,
                             basic=step == 1, periodic=step == 3)
                self.assertLess(enemy.hp, hp)
                self.assertEqual(actor.hp - before, (hp - enemy.hp) * D('.05') * step)
            actor._buff(334332, now, duration=1000)
            self.assertEqual(actor.active_buffs[actor.id, 334332][1], now + 1000)
            enemy._buff(334111, now, actor.id, duration=2000)
            self.assertEqual(actor.active_buffs[actor.id, 334111][1], now + 2000)
            self.assertEqual(actor.bonus_lifesteal(enemy, now, reflected=True), 0)
            enemy.ordinary_obstacle = True
            self.assertEqual(actor.bonus_lifesteal(enemy, now), 0)

    def test_counter_survives_a_miss_and_restarts_at_one_after_cooldown_reset(self):
        self.dash(1)
        self.enemy.position = (X + 216, Y + 160)
        self.dash(-1)
        self.assertEqual(self.actor.buff_stacks[334233], 2)
        self.assertFalse(self.cast(self.arena, 1, X + 432))
        self.assertEqual(self.actor.buff_stacks[334233], 2)
        self.actor.cooldowns[1] = self.clock()
        self.assertTrue(self.cast(self.arena, 1, X + 432))
        self.assertEqual(self.actor.buff_stacks[334233], 1)
        self.assertEqual(self.actor.active_buffs[1, 334233][1], self.clock() + 3000)

    def test_rebirth_clears_pending_third_dash_and_starts_fresh(self):
        self.enemy.position = (X + 110, Y)
        self.dash(1)
        self.dash(-1)
        self.assertEqual(self.slot_id(self.actor), 334023)
        self.assertTrue(self.cast(self.arena, 2, X + 400))
        self.step(self.arena, self.clock, 2500)
        self.assertEqual(self.slot_id(self.actor), 334021)
        self.assertFalse(self.actor.has_buff(334232, self.clock()))
        self.assertLessEqual(self.actor.cooldowns[1], self.clock())
        self.dash(1)
        self.assertEqual(self.actor.e_second_until, self.clock() + 2000)
        self.assertEqual(self.slot_id(self.actor), 334023)

    def test_six_grazes_each_use_the_last_ms_and_never_grant_seven(self):
        self.enemy.position = (X + 216, Y + 59)
        for step, window in enumerate((2000, 500, 200, 50, 20, 0), 1):
            self.dash(1 if step % 2 else -1)
            self.assertIsNone(self.actor.dash)
            self.assertEqual(self.slot_id(self.actor), 334023 if window else 334021)
            self.assertEqual(self.actor.has_buff(334232, self.clock()), bool(window))
            if window:
                self.assertEqual(self.actor.e_second_until, self.clock() + window)
                self.assertEqual(self.actor.active_buffs[1, 334232][1], self.clock() + window)
                self.step(self.arena, self.clock, window - 1)
        self.assertEqual(self.actor.cooldowns[1], self.clock() + 6000)
        self.assertFalse(self.cast(self.arena, 1, X + 432))
        self.step(self.arena, self.clock, 5999)
        self.assertFalse(self.cast(self.arena, 1, X + 432))
        self.step(self.arena, self.clock, 1)
        self.dash(1)
        self.assertEqual(self.actor.e_second_until, self.clock() + 2000)

    def test_each_unused_grant_expires_at_its_own_deadline_even_between_ticks(self):
        for step, window in enumerate((2000, 500, 200, 50, 20), 1):
            with self.subTest(step=step):
                arena, clock, actor, _, slot = self.make(59, 1, copy=False, dist=216)
                for i in range(step):
                    self.assertTrue(self.cast(arena, slot, X if i % 2 else X + 432))
                    self.step(arena, clock, 720)
                landed = clock()
                self.assertEqual(actor.e_second_until, landed + window)
                arena.tick(clock.advance(window + 13))
                self.assertFalse(actor.has_buff(334232, clock()))
                self.assertEqual(actor.cooldowns[1], landed + window + 6000)
                self.assertEqual(self.slot_id(actor), 334021)
                self.assertFalse(self.cast(arena, slot, X if step % 2 else X + 432))

    def test_one_early_press_per_landing_through_six_for_native_and_copied_e(self):
        for copy in (False, True):
            with self.subTest(copy=copy):
                arena, clock, actor, enemy, slot = self.make(59, 1, copy=copy, dist=216)
                actor.cooldowns[2] = clock() + 25000
                actor.cooldowns[10] = clock() + 8000
                self.assertTrue(self.cast(arena, slot, X + 432))
                for step, early in enumerate((240, 160, 100, 60, 40, 0), 1):
                    destination = X if step % 2 else X + 432
                    _, _, _, cd, opens = struct.unpack_from('<IBbQQ', actor._cooldown(1)[1])
                    self.assertEqual(cd, 0)
                    self.assertEqual(opens, clock() + 720 - early if early else 0)
                    self.step(arena, clock, 720 - early - 1)
                    self.cast(arena, slot, X + 216, Y + 400)
                    self.step(arena, clock, 1)
                    if early:
                        self.cast(arena, slot, destination)
                        self.cast(arena, slot, X + 216, Y + 400)
                        self.step(arena, clock, early)
                    self.assertEqual(actor.position_at(clock()), (X + 432 if step % 2 else X, Y))
                    self.assertEqual(actor.motion is not None, step < 6)
                    self.assertFalse(actor.has_buff(334232, clock()))
                    if copy:
                        self.assertFalse(enemy.has_buff(334111, clock()))
                self.assertEqual(self.slot_id(actor), 330201 if copy else 334021)
                self.assertLessEqual(actor.cooldowns[2], clock())
                self.assertLessEqual(actor.cooldowns[10], clock())
                if not copy:
                    self.assertEqual(actor.cooldowns[1], clock() + 6000)

    def test_buffered_sixth_dash_can_start_even_if_a_tick_skips_the_whole_grant(self):
        for direction in (1, -1, 1, -1):
            self.dash(direction)
        self.assertTrue(self.cast(self.arena, 1, X + 432))
        self.step(self.arena, self.clock, 690)
        self.cast(self.arena, 1, X)
        self.step(self.arena, self.clock, 15)
        landing = self.clock() + 15
        self.arena.tick(self.clock.advance(35))
        self.assertEqual(self.actor.dash['step'], 6)
        self.assertEqual(self.actor.dash['end'], landing + 720)
        self.step(self.arena, self.clock, 700)
        self.assertIsNone(self.actor.dash)
        self.assertEqual(self.actor.cooldowns[1], self.clock() + 6000)

    def test_switching_targets_keeps_the_dash_tier_and_no_trail_earns_a_refund(self):
        arena, clock, actor, enemy, slot = self.make(59, 1, copy=False, dist=216, extra_bots=(10000019,))
        other = arena.actors[3]
        other.position, other.motion = (X + 216, Y + 200), None
        other.max_hp = other.hp = D(1000000)
        other.stats.update(iArmor='100', iEgArmor='150')
        actor.cooldowns[2] = actor.cooldowns[10] = clock() + 20000
        for dest in (X + 432, X, X + 432):
            self.assertTrue(self.cast(arena, slot, dest))
            self.step(arena, clock, 720)
        other.position = (X + 216, Y)
        self.assertTrue(self.cast(arena, slot, X))
        self.step(arena, clock, 260)
        self.assertEqual(actor.active_buffs[3, 334111][1], clock() + 4000)
        self.assertEqual(other.combat_stat('iArmor', clock()), 80)
        self.assertEqual(other.combat_stat('iEgArmor', clock()), 120)
        self.step(arena, clock, 460)
        original = actor.cooldowns[2]
        self.assertEqual(actor.cooldowns[10], original)
        self.assertTrue(self.cast(arena, slot, X + 432))
        self.step(arena, clock, 260)
        expected = clock() + (original - clock()) * 3 // 4
        self.assertEqual(actor.cooldowns[2], expected)
        self.assertEqual(actor.cooldowns[10], original)
        self.step(arena, clock, 460)
        self.assertEqual(actor.cooldowns[2], expected)
        for target in (enemy, other):
            target.position = (X + 216, Y + 200)
        self.assertTrue(self.cast(arena, slot, X))
        self.step(arena, clock, 720)
        other.position = (X + 216, Y)
        self.step(arena, clock, 1100)
        self.assertTrue(other.has_buff(334111, clock()))
        self.assertEqual(actor.cooldowns[2], expected)
        self.assertEqual(actor.cooldowns[10], original)

    def test_sixth_contact_readies_r_and_space_with_packets_then_e_goes_on_cooldown(self):
        self.actor.cooldowns[2] = self.actor.cooldowns[10] = self.clock() + 25000
        for direction in (1, -1, 1, -1, 1):
            self.dash(direction)
        self.assertTrue(self.cast(self.arena, 1, X))
        packets = self.arena.tick(self.clock.advance(260))
        timers = {slot:end for code, body in packets if code == 1572
                  for _,slot,_,end,_ in [struct.unpack_from('<IBbQQ',body)]}
        for slot in (2, 10):
            self.assertEqual(self.actor.cooldowns[slot], self.clock())
            self.assertEqual(timers[slot], self.clock())
        self.assertEqual(self.actor.active_buffs[2, 334111][1], self.clock() + 4000)
        self.step(self.arena, self.clock, 460)
        self.assertEqual(self.actor.cooldowns[1], self.clock() + 6000)
        self.assertTrue(self.cast(self.arena, 10, X))
        self.assertTrue(self.cast(self.arena, 2, X))

    def test_too_early_press_is_discarded_and_next_window_does_not_inherit_time(self):
        self.assertTrue(self.cast(self.arena, 1, X + 432))
        self.step(self.arena, self.clock, 479)
        self.cast(self.arena, 1, X)
        self.step(self.arena, self.clock, 241)
        self.assertIsNone(self.actor.dash)
        self.assertEqual(self.actor.e_second_until, self.clock() + 2000)
        self.dash(-1)
        self.assertEqual(self.actor.e_second_until, self.clock() + 500)
        self.step(self.arena, self.clock, 500)
        self.assertEqual(self.actor.cooldowns[1], self.clock() + 6000)
        self.assertFalse(self.cast(self.arena, 1, X + 432))

    def test_missed_second_dash_discards_early_input_and_stale_first_timer(self):
        self.dash(1)
        self.enemy.position = (X + 216, Y + 160)
        self.assertTrue(self.cast(self.arena, 1, X))
        self.assertEqual(self.actor.e_second_until, 0)
        self.step(self.arena, self.clock, 600)
        self.cast(self.arena, 1, X + 432)
        self.step(self.arena, self.clock, 120)
        self.assertIsNone(self.actor.dash)
        self.assertFalse(self.actor.has_buff(334232, self.clock()))
        self.assertEqual(self.slot_id(self.actor), 334021)
        end = self.clock() + 6000
        self.assertEqual(self.actor.cooldowns[1], end)
        self.step(self.arena, self.clock, 1500)
        self.assertEqual(self.actor.cooldowns[1], end)
        self.assertFalse(self.cast(self.arena, 1, X + 432))

    def test_interrupt_before_landing_discards_press_and_starts_cooldown(self):
        self.assertTrue(self.cast(self.arena, 1, X + 432))
        self.step(self.arena, self.clock, 500)
        self.assertTrue(self.enemy.has_buff(334111, self.clock()))
        self.cast(self.arena, 1, X)
        self.actor.interrupt(self.clock())
        self.assertEqual(self.actor.cooldowns[1], self.clock() + 6000)
        self.step(self.arena, self.clock, 220)
        self.assertIsNone(self.actor.dash)
        self.assertFalse(self.actor.has_buff(334232, self.clock()))
        self.assertEqual(self.slot_id(self.actor), 334021)

    def test_recast_templates_default_to_first_window(self):
        for buff in (334232, 627232, 628232):
            self.assertEqual(int(table_row('BuffTemplate_table.xml', nBuffId=buff)['iPersistTime']), 2000)

    def test_a_missed_first_dash_never_grants_a_follow_up_from_the_trail(self):
        self.enemy.position = (X + 216, Y + 100)
        self.dash(1)
        self.assertEqual(self.actor.cooldowns[1], self.clock() + 6000)
        self.enemy.position = (X + 216, Y)
        self.step(self.arena, self.clock, 1100)
        self.assertTrue(self.enemy.has_buff(334111, self.clock()))
        self.assertEqual(self.slot_id(self.actor), 334021)


if __name__ == "__main__":
    unittest.main()
