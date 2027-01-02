"""Black Panther's Vibranium armour, Dracula's HP curve and guarded blood ritual.

Run from the project root:
    runtime\\python\\python.exe -B -X utf8 tools/test_panther_dracula.py
"""
import math
import pathlib
import random
import struct
import sys
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / 'server')):
    if path not in sys.path:
        sys.path.insert(0, path)

from tools.test_aquaman_panda import KitBattle
from tools.test_kakashi_copied_p5 import D, PLAYER
from bangbang.gameplay.tanks.dracula import RITUAL_GUARD
from bangbang.gameplay.tanks.panther import (ARMOR_BUFF, ARMOR_STEPS, BURST_JUMP_MS, BURST_RANGE,
                                             BURST_REST_MS, BURST_SKILL, BURST_STEPS, FINALE_PUSH, FINALE_RADIUS,
                                             FINALE_SKILL, REST_BUFF, WAVE_MS, WAVE_PUSH, WAVE_SKILL)
from bangbang.gameplay.tanks.saitama import THIN_BASE_HP
from bangbang.network import ws_bridge
from bangbang.network.combat_codecs import BURST_HERE_INPUT
from bangbang.persistence.template_repo import tank_stats

HP_CURVE = [3000, 3120, 3301, 3541, 3840, 4200]


class PantherDraculaTest(KitBattle):
    # Black Panther: Vibranium armour
    def strike_panther(self, share, **kwargs):
        """One enemy hit that takes this share of his max HP; return what he really lost."""
        before = self.p.hp
        self.t.damage(self.p.max_hp * D(share) / D('.85'), self.clock(), target=self.p,
                      school='true', critical_handled=True, **kwargs)
        return before - self.p.hp

    def stacks(self):
        return self.p.buff_stacks.get(ARMOR_BUFF, 0) if self.p.has_buff(ARMOR_BUFF, self.clock()) else 0

    def fill(self):
        self.p.hp = self.p.max_hp
        self.strike_panther('.31')
        self.assertEqual(self.stacks(), ARMOR_STEPS)

    def waves(self, packets, skill=WAVE_SKILL):
        needle = struct.pack('<I', skill)
        return sum(body.count(needle) for mid, body in packets if mid == 1564)

    def test_armour_by_school_and_teddy_break(self):
        for school, basic in (('physical', True), ('physical', False), ('energy', False), ('true', False)):
            with self.subTest(school=school, basic=basic):
                self.battle(100, 1)
                armoured = self.hurt(school, basic)
                self.t._buff(306341, self.clock(), self.p.id, duration=1000)
                self.assertAlmostEqual(float(armoured / self.hurt(school, basic)), .85 if school=="true" else .8, delta=.005)

    def test_panther_base_hp_and_skin(self):
        from bangbang.persistence.template_repo import table_row
        for level, old in enumerate([3124, 3249, 3437, 3687, 3998, 4373], 1):
            self.assertEqual(int(tank_stats(10000100, level)['iHp']), round(old * 1.05))
        item = table_row('ItemTemplate_table.xml', nItemId=2910012)
        self.assertEqual((item['szName'], item['iQuality'], item['iReuseB']), ('Erik Killmonger', '4', '816'))

    def test_control_dodge_and_duration(self):
        for effect in (385223, 375421):  # stun, slow
            self.battle(100, 1)
            now = self.clock()
            rolls = iter([.199, .2])
            self.arena.rng.random = lambda: next(rolls)
            self.assertFalse(self.t._buff(effect, now, self.p.id, duration=1000))
            self.assertFalse(self.p.has_buff(effect, now))
            self.t._buff(effect, now, self.p.id, duration=1000)
            self.assertEqual(self.p.active_buffs[self.p.id, effect][1], now + 800)
            # No extra rolls, even for a control template from a friendly source.
            self.p._buff(effect, now, duration=1000)
            self.assertEqual(self.p.active_buffs[self.p.id, effect][1], now + 1000)
            self.p._buff(effect, now, self.t.id, duration=1000)
            self.assertEqual(self.p.active_buffs[self.t.id, effect][1], now + 1000)
            self.t.camp = self.p.camp
            self.t._buff(effect, now, self.p.id, duration=1100)
            self.assertEqual(self.p.active_buffs[self.p.id, effect][1], now + 1100)

    def test_lost_hp_charges_the_suit_in_twenty_steps(self):
        self.battle(100, 1)
        self.p.hp = self.p.max_hp
        for share, stacks in (('.014', 0), ('.002', 1), ('.12', 9), ('.15', 19), ('.015', 20), ('.3', 20)):
            self.strike_panther(share)
            self.assertEqual(self.stacks(), stacks)

    def test_shield_and_own_side_do_not_charge_the_suit(self):
        self.battle(100, 1)
        self.p.add_shield(349112, self.p.max_hp, self.clock())
        self.strike_panther('.2')
        self.assertEqual(self.stacks(), 0)
        self.p.shields = ()
        self.p.damage(self.p.max_hp * D('.2'), self.clock(), target=self.p, school='true', allow_friendly=True)
        self.assertEqual(self.stacks(), 0)

    def test_charge_holds_eight_seconds_then_drains(self):
        self.battle(100, 1)
        self.fill()
        self.tick(7900)
        self.assertEqual(self.stacks(), 20)
        self.tick(1100)
        self.assertEqual(self.stacks(), 16)  # One step every 250 ms, rounded up to the next 20 ms tick.
        self.tick(4400)
        self.assertEqual((self.stacks(), self.p.charge), (0, 0))

    def charge_to(self, steps):
        self.p.hp = self.p.max_hp
        self.strike_panther(D(steps) * D('.015') + D('.001'))
        self.assertEqual(self.stacks(), steps)

    def e_skill(self):
        return next(i for i in (375201, BURST_SKILL) if struct.pack('<I', i) in self.p._cooldown(1)[1])

    def burst(self, spot):
        """Press E with a charged suit and land; return the packets up to the explosion."""
        packets = list(self.cast(self.arena, 1, *spot, target=0))
        self.assertTrue(packets)
        return packets + (self.tick(BURST_JUMP_MS) if self.p.combo else [])  # On the spot there is no leap.

    def test_half_a_suit_turns_e_into_the_burst(self):
        self.battle(100, 1)
        self.charge_to(BURST_STEPS - 1)
        self.assertEqual(self.e_skill(), 375201)
        needle = struct.pack('<I', BURST_SKILL)
        before = self.p.hp
        packets = self.t.damage(self.p.max_hp * D('.015') / D('.85'), self.clock(), target=self.p,
                                school='true', critical_handled=True)[0]
        self.assertLess(self.p.hp, before)
        self.assertEqual((self.stacks(), self.e_skill()), (BURST_STEPS, BURST_SKILL))
        self.assertTrue(any(mid == 1572 and needle in body for mid, body in packets))
        self.tick(8100)  # The charge drains below half: E is the dash again.
        self.assertEqual((self.stacks(), self.e_skill()), (BURST_STEPS - 1, 375201))

    def test_only_e_releases_the_energy(self):
        for slot in (0, 2, 10):
            with self.subTest(slot=slot):
                self.battle(100, max(slot, 1))
                self.fill()
                self.p.cooldowns[slot] = 0
                self.assertEqual(self.waves(self.cast(self.arena, slot, *self.spot, target=self.t.id)), 0)
                self.assertEqual(self.stacks(), ARMOR_STEPS)

    def test_burst_leaps_to_the_spot_and_leaves_the_dash_cooldown_alone(self):
        for ready_in, aim, leap in ((0, 200, 200), (5000, 200, 200), (0, 900, BURST_RANGE), (0, 0, 0)):
            with self.subTest(ready_in=ready_in, aim=aim):
                self.battle(100, 1, dist=-400)
                self.fill()
                ready_at = self.p.cooldowns[1] = self.clock() + ready_in
                packets = self.burst((PLAYER[0] + aim, PLAYER[1]))
                self.assertEqual(self.waves(packets), 1)
                self.assertAlmostEqual(self.p.position_at(self.clock())[0] - PLAYER[0], leap, delta=1)
                self.assertEqual((self.p.charge, self.stacks(), self.p.cooldowns[1]), (0, 0, ready_at))
                self.assertEqual(self.e_skill(), 375201)
                self.assertIsNone(self.p.combo)

    def press_short(self, option=BURST_HERE_INPUT, slot=1, x=0, y=0):
        """A short press on E carries an option byte; the server ignores its aim."""
        return self.arena.handle_for(1, 503, struct.pack('<IIBhhB', self.arena.scene_id, 0, slot, x, y, option))

    def test_short_press_bursts_on_the_spot(self):
        for ready_in in (0, 5000):
            with self.subTest(ready_in=ready_in):
                self.battle(100, 1, dist=60)
                self.fill()
                ready_at = self.p.cooldowns[1] = self.clock() + ready_in
                packets = self.press_short()
                self.assertEqual(self.waves(packets), 1)  # At once, without a leap.
                self.assertFalse([mid for mid, _ in packets if mid == 1578])
                self.assertEqual((self.p.position, self.p.motion, self.p.combo), (PLAYER, None, None))
                self.assertEqual((self.p.charge, self.stacks(), self.p.cooldowns[1]), (0, 0, ready_at))
                self.assertEqual(self.e_skill(), 375201)
                self.tick(WAVE_MS + 300)
                self.assertLess(self.t.hp, self.t.max_hp)
                self.assertAlmostEqual(self.t.position_at(self.clock())[0] - PLAYER[0], 60 + WAVE_PUSH[1], delta=3)
                self.assertEqual(self.p.position_at(self.clock()), PLAYER)

    def test_short_press_bursts_while_walking(self):
        self.battle(100, 1)
        self.fill()
        motion = self.p.motion = (PLAYER, (PLAYER[0] + 100, PLAYER[1]), self.clock(), self.clock() + 500)
        self.clock.advance(100)
        packets = self.press_short()
        self.assertEqual(self.waves(packets), 1)
        self.assertEqual(self.p.motion, motion)

    def test_short_press_is_refused_without_energy_or_with_another_option(self):
        self.battle(100, 1)
        self.charge_to(BURST_STEPS - 1)
        self.press_short()
        self.assertEqual((self.stacks(), self.p.combo, self.p.cooldowns[1]), (BURST_STEPS - 1, None, 0))  # Not the dash either.
        self.battle(100, 1)
        self.charge_to(BURST_STEPS)
        for option, slot in ((1, 1), (4, 1), (BURST_HERE_INPUT, 2), (1, 2)):
            self.assertEqual(self.waves(self.press_short(option, slot)), 0, (option, slot))
        self.p.blocked = lambda action, now: True
        self.assertEqual(self.waves(self.press_short()), 0)
        self.assertEqual(self.stacks(), BURST_STEPS)

    def test_other_tanks_refuse_the_option_byte_on_e(self):
        for tank in (67, 77, 87, 55):
            with self.subTest(tank=tank):
                self.battle(tank, 1)
                self.p.cooldowns[1] = 0
                x, y = self.spot
                self.assertEqual({mid for mid, _ in self.press_short(x=int(x), y=int(y))} - {1560}, set())
                self.assertEqual((self.p.position_at(self.clock()), self.p.cooldowns[1]), (PLAYER, 0))

    def test_gateway_accepts_the_option_only_on_e(self):
        check = lambda slot, option: ws_bridge.NativeGuard._validate_m4(
            None, 503, struct.pack('<IIBhhB', 7, 0, slot, 0, 0, option))
        check(1, BURST_HERE_INPUT)
        for slot, option in ((0, BURST_HERE_INPUT), (2, BURST_HERE_INPUT), (10, BURST_HERE_INPUT), (1, 6)):
            with self.assertRaises(ValueError):
                check(slot, option)

    def test_bot_bursts_on_the_spot_when_the_enemy_is_close(self):
        from bangbang.ai.legacy.tanks import bot_ai08
        for dist, here in ((100, True), (250, False)):
            for retreat in (False, True):
                with self.subTest(dist=dist, retreat=retreat):
                    self.battle(100, 1, dist=dist)
                    self.fill()
                    now, target = self.clock(), dict(id=self.t.id, pos=self.spot, hp=1)
                    brain = {'goal': (PLAYER[0] - 300, PLAYER[1])}
                    found = [c for c in bot_ai08.choices(self.p, brain, target, [target], self.spot, retreat, False, now) if c[0] == 1]
                    self.assertEqual(bool(found) and found[0][1] == PLAYER, here)
                    self.assertLessEqual(len(found), 1)
                    if here:
                        from bangbang.ai.legacy_policy import perform
                        self.assertEqual(self.waves(perform(self.arena, self.p, *found[0], now)), 1)
                        self.assertIsNone(self.p.combo)

    def test_more_energy_makes_a_stronger_wave(self):
        for steps in range(10, 21):
            share, radius, push = steps / 100, 150 + 7 * (steps - 10), 80 + 10 * (steps - 10)
            for dist, hit in ((radius - 3, True), (radius + 3, False)):
                with self.subTest(steps=steps, dist=dist):
                    self.battle(100, 1, dist=dist)
                    self.charge_to(steps)
                    hits, damage = [], self.p.damage
                    self.p.damage = lambda raw, *a, **k: (hits.append(float(raw / self.p.max_hp)), damage(raw, *a, **k))[1]
                    self.burst(PLAYER)
                    self.tick(WAVE_MS + 300)
                    self.assertEqual(len(hits), hit)
                    if hit:
                        self.assertEqual(hits[0], share)
                    moved = math.dist(self.t.position_at(self.clock()), PLAYER) - dist
                    self.assertAlmostEqual(moved, push if hit else 0, delta=3)

    def test_wave_runs_outwards(self):
        """A near enemy is hit at once, one at the rim only when the front arrives."""
        for dist, near in ((60, True), (200, False)):
            with self.subTest(dist=dist):
                self.battle(100, 1, dist=dist)
                self.fill()
                self.burst(PLAYER)
                self.tick(60)
                self.assertEqual(self.t.hp < self.t.max_hp, near)
                self.tick(WAVE_MS)
                self.assertLess(self.t.hp, self.t.max_hp)

    def test_control_cannot_stop_the_leap(self):
        self.battle(100, 1)
        self.fill()
        self.cast(self.arena, 1, PLAYER[0], PLAYER[1] + 200, target=0)
        self.tick(100)
        self.t._buff(385223, self.clock(), self.p.id)
        self.assertEqual(self.waves(self.tick(BURST_JUMP_MS)), 1)

    def test_wave_does_not_push_a_control_immune_tank(self):
        self.battle(100, 1)
        self.fill()
        self.t.cc_immune = lambda now, slow=False: True
        self.burst(PLAYER)
        self.tick(WAVE_MS + 50)
        self.assertLess(self.t.hp, self.t.max_hp)
        self.assertIsNone(self.t.motion)

    def test_rejected_press_keeps_the_energy(self):
        self.battle(100, 1)
        self.fill()
        self.assertFalse(self.cast(self.arena, 1, -500, -500, target=0))
        self.assertEqual(self.stacks(), ARMOR_STEPS)
        self.p.charge = D('.12')
        self.p.cooldowns[1] = self.clock() + 1000
        self.assertFalse(self.cast(self.arena, 1, *self.spot, target=0))

    def test_after_a_burst_the_suit_rests_five_seconds(self):
        for aim, leap in ((0, 0), (200, BURST_JUMP_MS)):
            with self.subTest(aim=aim):
                self.battle(100, 1, dist=-400)
                self.fill()
                self.burst((PLAYER[0] + aim, PLAYER[1]))  # Returns when the wave starts, with or without a leap.
                self.assertTrue(self.p.has_buff(REST_BUFF, self.clock()))
                for wait in (100, BURST_REST_MS - 200):
                    self.tick(wait)
                    self.p.hp = self.p.max_hp
                    lost = self.strike_panther('.2')
                    self.assertAlmostEqual(float(lost / self.p.max_hp), .2, delta=.001)  # Still 15% less than what was sent.
                    self.assertEqual((self.p.charge, self.stacks(), self.e_skill()), (0, 0, 375201))
                    self.assertTrue(self.p.has_buff(REST_BUFF, self.clock()))
                self.tick(140)
                self.assertFalse(self.p.has_buff(REST_BUFF, self.clock()))
                self.charge_to(BURST_STEPS)
                self.assertEqual(self.e_skill(), BURST_SKILL)

    def test_space_range_and_no_cost_without_target(self):
        for dist, valid in ((288, True), (289, False), (-180, False)):
            self.battle(100, 2, dist=dist)
            before = self.p.cooldowns[2]
            self.cast(self.arena, 2, PLAYER[0] + 400, target=0)
            self.assertEqual(bool(self.p.combo), valid)
            self.assertEqual(self.p.cooldowns[2], self.clock() + 25000 if valid else before)

    def test_space_rejects_scenery_even_in_splash(self):
        for flags in [dict(map_object=True), dict(base=True), dict(map_turret=True),
                      dict(wall=True), dict(npc_template=20006, owner=3), dict(totem=True)]:
            self.battle(100, 2)
            self.t.info.update(flags)
            self.cast(self.arena, 2, *self.spot)
            self.assertIsNone(self.p.combo)
            self.assertEqual(self.p.cooldowns[2], 0)
            self.assertEqual(self.p.position, PLAYER)
        self.battle(100, 2)
        self.t.camp = self.p.camp
        self.cast(self.arena, 2, *self.spot)
        self.assertIsNone(self.p.combo)
        self.assertEqual(self.p.cooldowns[2], 0)

    def test_space_cursor_then_direction_tanks_hp_and_retarget(self):
        self.arena, self.clock, self.p, self.t, _ = self.make(100, 2, copy=False, extra_bots=(10000019,)*3)
        self.arena.bot_attacks = False
        tank, summon, wall = (self.arena.actors[i] for i in (3,4,5))
        for actor, dx in [(self.t, 150), (tank, 200), (summon, 220), (wall, 160)]:
            actor.position, actor.motion = (PLAYER[0]+dx, PLAYER[1]), None
            actor.pk_safe_until = 0
            actor.cooldowns = dict.fromkeys(actor.cooldowns, 2**60)
        self.arena.actors = {a.id:a for a in (self.p, self.t, tank, summon, wall)}
        tank.hp = tank.max_hp / 2
        summon.info.update(npc_template=20003, owner=3)
        summon.hp = summon.max_hp / 10
        wall.info.update(map_object=True)
        now = self.clock()
        far = (PLAYER[0]+600, PLAYER[1])
        pick = lambda aim: self.p._space_target(PLAYER, aim, 288, now)
        self.assertIs(pick(far), tank)
        self.assertIs(pick((PLAYER[0]+160, PLAYER[1])), self.t)
        self.cast(self.arena, 2, PLAYER[0]+150, target=wall.id)
        cast = self.p.combo
        self.assertEqual(cast['target'], self.t.id)
        self.t.hp = 0
        self.p.on_target_death(self.t, now)
        self.p._space_hit(cast, now+600)
        self.assertEqual(cast['target'], tank.id)
        self.assertEqual(wall.hp, wall.max_hp)
        tank.hp = 0
        summon.hp = summon.max_hp
        summon.position = (PLAYER[0]-100, PLAYER[1])  # Behind him: the chase has no direction.
        self.p._space_hit(cast, now+1100)
        self.assertEqual(cast['target'], summon.id)
        self.p._space_final(cast, now+1200)
        self.assertEqual((wall.hp, wall.motion), (wall.max_hp, None))

    def hunt(self, *hp):
        """Space on the first of several enemies with these HP shares; self.victims collects who each slash went for."""
        self.arena, self.clock, self.p, self.t, _ = self.make(100, 2, copy=False, extra_bots=(10000019,)*3)
        self.arena.bot_attacks = False
        foes = [self.t, *(self.arena.actors[i] for i in (3,4,5))][:len(hp)]
        self.arena.actors = {a.id:a for a in (self.p, *foes)}
        for i, foe in enumerate(foes):
            foe.camp = self.t.camp
            foe.position, foe.motion, foe.pk_safe_until = (PLAYER[0]+150, PLAYER[1]+100*i), None, 0
            foe.cooldowns = dict.fromkeys(foe.cooldowns, 2**60)
        self.cast(self.arena, 2, *foes[0].position, target=foes[0].id)
        for foe, share in zip(foes, hp):  # The cast of this helper sets the target's HP.
            foe.max_hp = D(2200)
            foe.hp = foe.max_hp*D(str(share))
        self.victims, hit = [], self.p._space_hit
        def watch(cast, now):
            before, packets = cast['slashes'], hit(cast, now)
            if cast['slashes'] > before:
                self.victims.append(cast['target'])
            return packets
        self.p._space_hit = watch
        return foes

    def test_space_hunts_the_weakest_70_percent_of_the_time(self):
        foes = self.hunt(1, .5, .9)
        self.arena.rng = random.Random(1)
        picks = [self.p._space_next(self.p.position, self.clock()).id for _ in range(2000)]
        self.assertAlmostEqual(picks.count(foes[1].id)/2000, .7, delta=.04)
        self.assertEqual(set(picks), {foes[0].id, foes[1].id})  # Otherwise the one beside the weakest.
        foes[2].hp = foes[2].max_hp*D('.1')
        picks = [self.p._space_next(self.p.position, self.clock()).id for _ in range(300)]
        self.assertEqual(max(set(picks), key=picks.count), foes[2].id)  # A new weakest takes over.

    def test_space_kill_gives_a_slash_and_moves_on(self):
        for kills, slashes in ((0, 6), (1, 7), (2, 8)):
            with self.subTest(kills=kills):
                foes = self.hunt(*[.001]*kills, *[1]*(4-kills))
                damage = self.p.damage
                self.p.damage = lambda raw, now, target=None, **kw: damage(raw if target in foes[:kills] else 0, now, target=target, **kw)
                with unittest.mock.patch.object(self.arena.rng, 'random', return_value=.5):
                    packets = self.tick(600+500*slashes+1200)
                self.assertEqual(len(self.victims), slashes)
                self.assertEqual(self.victims[:kills], [foe.id for foe in foes[:kills]])
                self.assertEqual(self.waves(packets, FINALE_SKILL), 1)
                self.assertIsNone(self.p.combo)
                self.assertFalse(self.p.is_untargetable())

    def test_space_extra_slashes_have_a_limit_and_need_his_own_kill(self):
        foes = self.hunt(1, 1)
        cast = self.p.combo
        foes[1].damage_credit = (foes[0].id, foes[0].generation)
        self.p.on_target_death(foes[1], self.clock())
        self.assertEqual(cast['left'], 6)
        foes[1].damage_credit = (self.p.id, self.p.generation)
        for _ in range(9):
            self.p.on_target_death(foes[1], self.clock())
        self.assertEqual(cast['left'], 10)

    def test_space_kill_before_the_finale_calls_it_back(self):
        foes = self.hunt(1, 1)
        self.p.damage = lambda raw, now, target=None, **kw: ([], False)
        self.tick(600+500*5+800)
        self.assertEqual((len(self.victims), self.p.combo['left']), (6, 0))
        foes[1].damage_credit = (self.p.id, self.p.generation)
        self.p.on_target_death(foes[1], self.clock())
        self.assertEqual(self.waves(self.tick(900), FINALE_SKILL), 0)
        self.assertEqual(len(self.victims), 7)
        self.assertEqual(self.waves(self.tick(1000), FINALE_SKILL), 1)

    def test_space_early_final_once_and_hud_cooldown(self):
        for delay in (100, 700, 3900):
            self.battle(100, 2)
            self.press()
            end = self.p.cooldowns[2]
            shown = lambda: struct.unpack_from('<IBbQ', self.p._cooldown(2)[1])[3]
            self.assertEqual(shown(), 0)
            self.assertFalse(self.p.cast(2, PLAYER, self.spot, 0, self.clock()))
            self.tick(delay)
            packets = self.cast(self.arena, 2, 0, 0, target=0)
            self.assertEqual(self.waves(packets, FINALE_SKILL), 1)
            self.assertIsNone(self.p.combo)
            self.assertFalse(self.p.is_untargetable())
            self.assertEqual(shown(), end)
            after = self.t.hp
            self.assertEqual(self.waves(self.tick(5000), FINALE_SKILL), 0)
            self.assertEqual(self.t.hp, after)

    def finale(self, dist, aside=(1, 0)):
        """Space with the enemy put at this distance just before the last cut; return packets, hits and how far he was pushed."""
        self.battle(100, 2)
        attack, hits = self.p.combat_stat('iAttack', self.clock()), []
        damage, last = self.p.damage, self.p._space_final
        place = []

        def record(raw, *args, **kwargs):
            hits.append((bool(place), float(raw / attack), float((self.t.max_hp - self.t.hp) / attack)))
            return damage(raw, *args, **kwargs)

        def final(cast, now):
            center = self.p.position_at(now)
            self.t.position, self.t.motion = (center[0] + dist * aside[0], center[1] + dist * aside[1]), None
            self.t.hp = self.t.max_hp / 2
            place.append(self.t.position)
            return last(cast, now)

        self.p.damage, self.p._space_final = record, final
        self.press()
        packets = self.tick(5000)
        self.assertEqual(len(place), 1)
        return packets, hits, math.dist(self.t.position_at(self.clock()), place[0])

    def test_last_cut_is_wide_and_throws_far(self):
        for dist, hit in ((FINALE_RADIUS - 3, True), (FINALE_RADIUS + 3, False)):
            with self.subTest(dist=dist):
                packets, hits, pushed = self.finale(dist)
                self.assertEqual(self.waves(packets, FINALE_SKILL), 1)
                self.assertEqual([round(raw, 2) for last, raw, _ in hits if not last], [2.45] * 6)
                finale = [raw - .15 * missing for last, raw, missing in hits if last]
                self.assertEqual([round(raw, 2) for raw in finale], [3.50] * hit)
                self.assertAlmostEqual(pushed, FINALE_PUSH if hit else 0, delta=3)

    def test_death_empties_the_suit(self):
        self.battle(100, 1)
        self.fill()
        self.t.damage(D(10**6), self.clock(), target=self.p, school='true')
        self.assertFalse(self.p.alive)
        self.assertEqual((self.p.charge, self.stacks()), (0, 0))

    def test_rest_ends_with_death(self):
        self.battle(100, 1)
        self.fill()
        self.press_short()
        self.p.hp = D(0)
        self.p.hp = self.p.max_hp
        self.p.on_spawn(self.clock())
        self.charge_to(1)

    def test_wall_that_eats_the_ultimate_does_not_lock_him(self):
        """Thuy Tinh's water wall (or Aquaman's dash) removes the bolt of R: he must be able to go on."""
        for how in ('wall', 'aquaman'):
            with self.subTest(how=how):
                self.battle(100, 10, dist=300)
                x, y = PLAYER
                if how == 'wall':
                    self.arena.water_rects = lambda now: ((x + 120, y - 100, x + 190, y + 100),)
                else:
                    self.arena._aquaman_absorbs = lambda owner, flight, now: bool(flight) and flight['kind'] == 'bullet'
                with unittest.mock.patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
                    self.press()
                self.assertIsNotNone(self.p.combo)
                self.tick(1500)
                now = self.clock()
                self.assertEqual(self.t.hp, self.t.max_hp)
                self.assertIsNone(self.p.combo)
                self.assertFalse(self.p.blocked('move', now) or self.p.blocked('attack', now))
                self.assertGreater(self.p._speed(now), 0)

    def freeze(self, ms):
        """A freeze by the enemy that really holds him for this long."""
        self.t._buff(353205, self.clock(), self.p.id, duration=round(ms / .8))

    def test_three_seconds_of_stun_set_the_suit_off(self):
        self.battle(100, 1)
        self.fill()
        self.t._buff(375421, self.clock(), self.p.id, duration=9000)
        self.freeze(1600)
        self.tick(1000)
        self.freeze(5000)  # a second freeze that follows without a pause
        self.assertEqual(self.waves(self.tick(1900)), 0)
        self.assertTrue(self.p.blocked('move', self.clock()))
        packets = self.tick(200)
        now = self.clock()
        self.assertEqual(self.waves(packets), 1)
        self.assertFalse(self.p.has_buff(353205, now) or self.p.has_buff(375421, now))
        self.assertFalse(self.p.blocked('move', now) or self.p.blocked('attack', now))
        self.assertGreater(self.p._speed(now), 0)
        self.assertEqual(self.stacks(), 0)
        self.tick(400)
        self.assertLess(self.t.hp, self.t.max_hp)
        self.freeze(5000)  # the suit rests: nothing to burst with
        self.assertEqual(self.waves(self.tick(4000)), 0)
        self.assertTrue(self.p.blocked('move', self.clock()))

    def test_stun_without_energy_or_with_a_pause_changes_nothing(self):
        self.battle(100, 1)
        self.charge_to(BURST_STEPS - 1)
        self.freeze(4500)
        self.assertEqual(self.waves(self.tick(4000)), 0)
        self.assertTrue(self.p.blocked('move', self.clock()))
        self.strike_panther('.03')  # the missing energy arrives while he is still held
        self.assertEqual(self.waves(self.tick(60)), 1)
        self.assertFalse(self.p.blocked('move', self.clock()))

        self.battle(100, 1)
        self.fill()
        packets = []
        for _ in range(2):
            self.freeze(2000)
            packets += self.tick(2200)
        self.assertEqual(self.waves(packets), 0)
        self.assertEqual(self.stacks(), ARMOR_STEPS)

    def test_panther_skills_no_longer_drain(self):
        for slot, ms in ((1, 1500), (10, 2500), (2, 5000)):
            with self.subTest(slot=slot):
                self.battle(100, slot)
                self.p.hp = D(1000)
                self.press()
                self.tick(ms)
                self.assertLess(self.t.hp, self.t.max_hp)
                self.assertEqual(self.p.hp, 1000)

    def test_kakashi_copy_gets_no_armour(self):
        for slot in (1, 10):
            with self.subTest(slot=slot):
                self.battle(100, slot, copy=True)
                lost = self.strike_panther('.3')
                self.assertAlmostEqual(float(lost / self.p.max_hp), .3 / .85, delta=.005)
                self.assertEqual(self.waves(self.cast(self.arena, self.slot, *self.spot, target=self.t.id)), 0)
                self.assertEqual(self.stacks(), 0)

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
