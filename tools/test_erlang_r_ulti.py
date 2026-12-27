"""Duong Tien R, 7s mark, and 4-phase Space (whirl 360, plant spear, 1.5x straight eye).

Run from the project root:
    python -X utf8 -B -m unittest tools.test_erlang_r_ulti -v
"""
import math
import random
import struct
import unittest
from unittest.mock import patch

from tools.test_kakashi_copied_p5 import BattleArena, PLAYER, VirtualClock, _bot
from bangbang.ai.legacy.tanks import bot_ai15
from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.gameplay.tanks.erlang import (
    EYE_CONTACT_RADIUS,
    EYE_RANGE,
    MARK_DURATION,
    PLANT_KNOCKUP,
    PLANT_RANGE,
    PLANT_SKILL,
    PLANT_WINDUP,
    R_HIT2_SKILL,
    ult_scale,
)
from bangbang.gameplay.tanks.robo import RoboActions
from bangbang.persistence.battle_persistence import dump_arena, restore_arena, resume_packets


def _skill_events(packets):
    """Unpack (caster_id, target_id, skill_id, startX, startY, x, y, is_ready) from S1564."""
    out = []
    for mid, body in packets:
        if mid != 1564:
            continue
        pos = 0
        for index, size in enumerate((12, 22, 22, 8, 8, 8, 4, 4, 4, 8)):
            count = struct.unpack_from('<H', body, pos)[0]
            pos += 2
            for _ in range(count):
                if index == 2:
                    out.append(struct.unpack_from('<IIIhhhhBB', body, pos))
                pos += size
    return out


def _cooldown_skill(actor, slot=2):
    return struct.unpack_from('<I', actor._cooldown(slot)[1])[0]


class ErlangRUltiTest(unittest.TestCase):
    def make(self, *, enemy_count=1, ally_count=0, map_id=19, npc_ids=()):
        clock = VirtualClock()
        bots = []
        oid = 2
        for i in range(enemy_count):
            b = _bot(10000019, oid)
            if oid in npc_ids:
                b['npc_template'] = 99999
            bots.append(b)
            oid += 1
        for i in range(ally_count):
            b = _bot(10000019, oid)
            b['side'] = 'allies'
            bots.append(b)
            oid += 1
        state = dict(
            char_id=555, name='T', tank_id=10000087, tank_level=1,
            room=dict(map_id=map_id, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589), bots=bots,
        )
        arena = BattleArena(state, clock=clock, rng=random.Random(7))
        arena.tick(clock.advance(3100))
        p = arena.player
        p.position, p.motion = PLAYER, None
        p.max_hp = p.hp = D(10000)
        enemies = [a for a in arena.actors.values()
                   if a.camp != p.camp and not a.info.get('map_object')
                   and a.id in range(2, 2 + enemy_count)]
        allies = [a for a in arena.actors.values()
                  if a.camp == p.camp and a.id != p.id and not a.info.get('map_object')
                  and a.id in range(2 + enemy_count, 2 + enemy_count + ally_count)]
        # Exclude map barrels/crates and turrets from exact HP/heal measurements.
        arena.actors = {a.id: a for a in [p, *enemies, *allies]}
        for a in enemies + allies:
            a.motion = None
            a.max_hp = a.hp = D(10**6)
        return arena, clock, p, enemies, allies

    def step(self, arena, clock, ms, dt=20):
        packets = []
        for _ in range(ms // dt):
            packets.extend(arena.tick(clock.advance(dt)))
        rem = ms % dt
        if rem:
            packets.extend(arena.tick(clock.advance(rem)))
        return packets

    def _no_stat(self):
        return patch.object(TankActions, 'combat_stat', lambda s, k, n: D(1000))

    def test_r_two_hits_and_mark_reward(self):
        with self._no_stat():
            a, c, p, (e1, e2), _ = self.make(enemy_count=2)
            e1.position = (PLAYER[0] + 150, PLAYER[1])   # inside 192
            e2.position = (PLAYER[0] + 230, PLAYER[1])   # outside 192, inside 260
            p.hp = D(5000)
            p.cooldowns[1] = c() + 10000
            hits = []
            orig = p.damage

            def track(raw, now, **kw):
                tg = kw.get('target')
                if tg in (e1, e2):
                    hits.append((tg.id, raw, now))
                return orig(raw, now, **kw)

            p.damage = track
            t0 = c()
            pkts1 = p.cast(10, p.position, p.position, 0, t0)
            self.assertTrue(pkts1)
            self.assertEqual([h[0] for h in hits], [e1.id])
            self.assertEqual(hits[0][1], D(600))
            self.assertTrue(e1.has_buff(361403, t0))
            self.assertFalse(e1.has_buff(361402, t0))  # no knockup on hit 1
            self.assertFalse(e2.has_buff(361403, t0))
            self.assertEqual(p.cooldowns[1], t0 + 10000)

            hits.clear()
            pkts2 = self.step(a, c, 380)
            self.assertEqual(hits, [])
            pkts2.extend(self.step(a, c, 20))
            self.assertTrue(any(ev[2] == R_HIT2_SKILL for ev in _skill_events(pkts2)))

            e1_hits = [h[1] for h in hits if h[0] == e1.id]
            e2_hits = [h[1] for h in hits if h[0] == e2.id]
            self.assertEqual(e1_hits, [D(760), D(450)])  # hit 2 + mark bonus
            self.assertEqual(e2_hits, [D(760)])           # newly marked on hit 2
            self.assertEqual(p.hp, D(5150))               # 1.5% of 10000
            self.assertEqual(p.cooldowns[1], t0 + 400 + round(9600 * 0.9))
            self.assertTrue(e1.has_buff(361402, c()))
            self.assertTrue(e2.has_buff(361402, c()))
            self.assertTrue(e1.has_buff(361403, c()))
            self.assertTrue(e2.has_buff(361403, c()))
            # Wait for 1s knockup to land -> slow 361406.
            self.step(a, c, 1100)
            self.assertTrue(e1.has_buff(361406, c()))
            self.assertTrue(e2.has_buff(361406, c()))

    def test_e_between_two_r_hits_and_stun_does_not_cancel_r2(self):
        with self._no_stat():
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            old_pos = PLAYER
            e1.position = (old_pos[0] + 500, old_pos[1])
            self.assertTrue(p.cast(10, old_pos, old_pos, 0, c()))
            # R hit 2 does NOT occupy ready, so E1+E2 works immediately.
            self.assertIsNone(p.ready)
            self.assertTrue(p.cast(1, old_pos, (old_pos[0] + 100, old_pos[1]), 0, c()))
            self.step(a, c, 100)
            self.assertTrue(p.cast(1, p.position_at(c()), (old_pos[0] + 100, old_pos[1]), 0, c()))
            self.step(a, c, 60)
            landed = p.position_at(c())
            self.assertGreater(landed[0], old_pos[0] + 100)
            e1.position = (landed[0] + 120, landed[1])
            # Stun before R2 fires must not cancel R2.
            e1._buff(361402, c(), p.id, duration=500)
            self.assertTrue(p.blocked('attack', c()))
            pkts = self.step(a, c, 300)
            r2_events = [ev for ev in _skill_events(pkts) if ev[2] == R_HIT2_SKILL]
            self.assertEqual(len(r2_events), 1)
            self.assertAlmostEqual(r2_events[0][3], landed[0], delta=5)
            self.assertTrue(e1.has_buff(361403, c()))

    def test_death_and_generation_cancel_r2_and_ult(self):
        with self._no_stat():
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 100, PLAYER[1])
            self.assertTrue(p.cast(10, PLAYER, PLAYER, 0, c()))
            p.commit_hp(D(0), c())
            pkts = self.step(a, c, 500)
            self.assertFalse(any(ev[2] == R_HIT2_SKILL for ev in _skill_events(pkts)))

            # Generation bump (respawn) also cancels a queued R2.
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 100, PLAYER[1])
            self.assertTrue(p.cast(10, PLAYER, PLAYER, 0, c()))
            p.generation += 1
            pkts = self.step(a, c, 500)
            self.assertFalse(any(ev[2] == R_HIT2_SKILL for ev in _skill_events(pkts)))

            # Death during Ulti ready cancels phase and ready.
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 100, PLAYER[1])
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 100, PLAYER[1]), 0, c()))
            self.assertIsNotNone(p.ready)
            p.commit_hp(D(0), c())
            self.step(a, c, 300)
            self.assertEqual(p.phase, 1)

    def test_mark_lasts_7s_with_armor_shred_not_shortened(self):
        with self._no_stat():
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 120, PLAYER[1])
            t0 = c()
            self.assertTrue(p.cast(10, PLAYER, PLAYER, 0, t0))
            self.assertTrue(e1.has_buff(361403, t0))
            self.assertTrue(e1.has_buff(361111, t0))
            self.assertTrue(p.has_buff(361404, t0))
            self.assertTrue(p.has_buff(361405, t0))
            self.assertEqual(e1.active_buffs[(e1.id, 361403)][1], t0 + MARK_DURATION)
            self.assertEqual(e1.active_buffs[(e1.id, 361111)][1], t0 + MARK_DURATION)
            self.assertEqual(p.active_buffs[(p.id, 361404)][1], t0 + MARK_DURATION)
            self.assertEqual(p.active_buffs[(p.id, 361405)][1], t0 + MARK_DURATION)
            self.assertEqual(e1.buff_stacks[361111], 1)

            # Passive 2s shred must NOT shorten remaining 7s shred.
            self.step(a, c, 1000)
            shred_end = e1.active_buffs[(e1.id, 361111)][1]
            p._apply_armor_shred(e1, c(), 2000)
            self.assertEqual(e1.active_buffs[(e1.id, 361111)][1], shred_end)
            self.assertEqual(e1.buff_stacks[361111], 1)

            # Still active at +6800 ms, gone after +7500 ms.
            self.step(a, c, 5800)
            self.assertTrue(e1.has_buff(361403, c()))
            self.assertTrue(e1.has_buff(361111, c()))
            self.step(a, c, 700)
            self.assertFalse(e1.has_buff(361403, c()))
            self.assertFalse(e1.has_buff(361111, c()))

    def test_mark_reduces_damage_only_against_marker(self):
        with self._no_stat():
            a, c, p, (e1,), (ally,) = self.make(enemy_count=1, ally_count=1)
            e1.position = (PLAYER[0] + 100, PLAYER[1])
            ally.position = (PLAYER[0] + 100, PLAYER[1] + 200)
            p.stats = dict(p.stats, iArmor='0', iEgArmor='0', iCentesis='0', iEgCtsis='0')
            ally.stats = dict(ally.stats, iArmor='0', iEgArmor='0', iCentesis='0', iEgCtsis='0')
            p.hp = D(10000)
            ally.hp = D(10000)
            e1.damage(D(1000), c(), target=p, ignore_armor=True, no_proc=True)
            base_dmg = D(10000) - p.hp
            p.hp = D(10000)
            # Mark e1 from Erlang.
            p._mark(e1, c())
            e1.damage(D(1000), c(), target=p, ignore_armor=True, no_proc=True)
            marked_vs_marker = D(10000) - p.hp
            e1.damage(D(1000), c(), target=ally, ignore_armor=True, no_proc=True)
            marked_vs_ally = D(10000) - ally.hp
            self.assertEqual(marked_vs_marker, base_dmg * D('.8'))
            self.assertEqual(marked_vs_ally, base_dmg)

    def test_ult_slash_range_and_heal_scale_with_marks_and_360_phase2(self):
        with self._no_stat():
            a, c, p, enemies, _ = self.make(enemy_count=6)
            # Place 6 enemies; mark 5 alive + 1 dead (dead must not count).
            for i, e in enumerate(enemies):
                e.position = (PLAYER[0] + 500, PLAYER[1] + i * 20)
            self.assertEqual(p._slash_range(c()), 192)
            self.assertEqual(p._ult_heal_rate(c()), D('.15'))

            # 1 mark -> range 216, heal 16%.
            p._mark(enemies[0], c())
            self.assertEqual(p._slash_range(c()), 216)
            self.assertEqual(p._ult_heal_rate(c()), D('.16'))

            # 5 alive marks + 1 dead mark -> capped at 312 and 20%.
            for e in enemies[1:]:
                p._mark(e, c())
            enemies[5].commit_hp(D(0), c())
            self.assertEqual(p._slash_range(c()), 312)
            self.assertEqual(p._ult_heal_rate(c()), D('.20'))

            # Move enemy 0 to 300 in front, enemy 1 to 300 behind.
            enemies[0].position = (PLAYER[0] + 300, PLAYER[1])
            enemies[1].position = (PLAYER[0] - 300, PLAYER[1])
            p.hp = D(5000)
            hp0_before, hp1_before = enemies[0].hp, enemies[1].hp
            pkts = p.cast(2, PLAYER, (PLAYER[0] + 100, PLAYER[1]), 0, c())
            # Preview dest distance equals computed slash range (312).
            ready_ev = [ev for ev in _skill_events(pkts) if ev[2] == 361301 and ev[7] == 1][0]
            self.assertAlmostEqual(math.dist((ready_ev[3], ready_ev[4]), (ready_ev[5], ready_ev[6])), 312, delta=1)
            pkts2 = self.step(a, c, 120)
            fire_ev = [ev for ev in _skill_events(pkts2) if ev[2] == 361301 and ev[7] == 0][0]
            self.assertAlmostEqual(math.dist((fire_ev[3], fire_ev[4]), (fire_ev[5], fire_ev[6])), 312, delta=1)
            # Phase 1 hits front cone only.
            self.assertLess(enemies[0].hp, hp0_before)
            self.assertEqual(enemies[1].hp, hp1_before)
            self.assertEqual(p.hp, D(6120))  # +150 mark heal (missing=4850), then +20% of 4850 = +970
            # Wait 0.5s gap (from slash impact at +100 -> ready at +600), then Phase 2 hits FULL 360 including behind!
            self.step(a, c, 400)
            self.assertEqual(p.cast(2, PLAYER, (PLAYER[0] + 100, PLAYER[1]), 0, c()), [])
            self.step(a, c, 100)
            self.assertEqual(_cooldown_skill(p, 2), 361601)
            p.hp = D(5000)
            hp1_before = enemies[1].hp
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 100, PLAYER[1]), 0, c()))
            self.step(a, c, 120)
            self.assertLess(enemies[1].hp, hp1_before)
            self.assertEqual(_cooldown_skill(p, 2), PLANT_SKILL)

    def test_ult_npc_heals_half(self):
        with self._no_stat():
            a, c, p, (npc,), _ = self.make(enemy_count=1, npc_ids=(2,))
            npc.position = (PLAYER[0] + 100, PLAYER[1])
            p.hp = D(5000)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 100, PLAYER[1]), 0, c()))
            self.step(a, c, 120)
            self.assertEqual(p.hp, D(5375))  # 7.5% of 5000 missing

    def test_plant_spear_fan_knockup_interrupt_and_eye_window(self):
        with self._no_stat():
            # 1) Interrupt during 300ms windup cancels plant spear and resets phase to 1.
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 250, PLAYER[1])
            hp0 = e1.hp
            p.phase = 3
            p.phase_end = c() + 5000
            p.phase_gap = 0
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.step(a, c, 100)
            pkts = p.on_control(e1, 361402, c())
            self.assertTrue(any(mid == 1583 and struct.unpack('<II', body)[1] == PLANT_SKILL for mid, body in pkts))
            self.assertEqual(p.phase, 1)
            self.step(a, c, 400)
            self.assertEqual(e1.hp, hp0)

            # 2) Clean cast: 300ms windup, 60 degree fan of radius 400, 150% AD, knockup 800ms (no slow),
            #    and 5s eye window counts from WHEN THE SPEAR LANDS.
            a, c, p, (e_in, e_out), _ = self.make(enemy_count=2)
            e_in.position = (PLAYER[0] + 340, PLAYER[1] + 180)   # 27.9 degrees off the aim, 385 away
            e_out.position = (PLAYER[0] + 200, PLAYER[1] + 125)  # 32 degrees off the aim
            p.phase = 3
            p.phase_end = c() + 5000
            p.phase_gap = 0
            p.hp = D(5000)
            hp_in, hp_out = e_in.hp, e_out.hp
            t_cast = c()
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, t_cast))
            self.step(a, c, PLANT_WINDUP - 20)
            self.assertEqual(e_in.hp, hp_in)
            self.step(a, c, 20)
            self.assertLess(e_in.hp, hp_in)
            self.assertEqual(e_out.hp, hp_out)
            self.assertEqual(e_in.active_buffs[(e_in.id, 361402)][1], t_cast + PLANT_WINDUP + PLANT_KNOCKUP)
            self.assertEqual(p.hp, D(5750))  # 15% of 5000 missing
            self.assertEqual(p.phase, 4)
            self.assertEqual(p.phase_end, t_cast + PLANT_WINDUP + 5000)
            # Knockup finishes without applying 361406 slow.
            self.step(a, c, PLANT_KNOCKUP + 60)
            self.assertFalse(e_in.has_buff(361406, c()))
            # Eye still usable at t_cast + 5200 (after old 5000ms from press!).
            self.step(a, c, (t_cast + 5200) - c())
            self.assertEqual(_cooldown_skill(p, 2), 361701)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.assertEqual(p.phase, 1)

    def test_heavenly_eye_straight_no_homing_and_1_5x_hitbox(self):
        with self._no_stat():
            # Hitbox 1.5x (radius 54): target 50 px off centerline is HIT.
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 250, PLAYER[1] + 50)
            p.phase = 4
            p.phase_end = c() + 5000
            p.phase_gap = 0
            p.hp = D(5000)
            hp0 = e1.hp
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.step(a, c, 900)
            self.assertLess(e1.hp, hp0)
            # At least first eye heals 15% of 5000 = 750.
            self.assertEqual(p.hp, D(5750))

            # No homing: target dodging far to the side is NOT hit.
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 300, PLAYER[1])
            p.phase = 4
            p.phase_end = c() + 5000
            p.phase_gap = 0
            hp0 = e1.hp
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            e1.position = (PLAYER[0] + 300, PLAYER[1] + 250)
            self.step(a, c, 900)
            self.assertEqual(e1.hp, hp0)

    def test_checkpoint_restore_and_reconnect_icons(self):
        with self._no_stat():
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            e1.position = (PLAYER[0] + 150, PLAYER[1])
            self.assertTrue(p.cast(10, PLAYER, PLAYER, 0, c()))
            saved = dump_arena(a)
            restored = restore_arena(a.state, saved, clock=c)
            pkts = self.step(restored, c, 420)
            self.assertTrue(any(ev[2] == R_HIT2_SKILL for ev in _skill_events(pkts)))

            # Reconnect at phase 3 -> Space button shows PLANT_SKILL (361611).
            for phase, expected in ((3, PLANT_SKILL), (4, 361701)):
                a, c, p, (e1,), _ = self.make(enemy_count=1)
                p.phase = phase
                p.phase_end = c() + 4000
                p.phase_gap = 0
                restored = restore_arena(a.state, dump_arena(a), clock=c)
                resumed = resume_packets(restored)
                slot2 = [struct.unpack_from('<IB', body)[0] for mid, body in resumed
                         if mid == 1579 and body[4] == 2]
                self.assertIn(expected, slot2)

    def test_only_the_host_gets_the_ownerless_slot_packet(self):
        # S1579 names no owner and always lands on player 1's button, so a second
        # human Dương Tiễn must send the form that carries an owner.
        a, c, p, (other,), _ = self.make()
        self.assertEqual(p._cooldown(2, True)[0], 1579)
        p.id, p.info['human'] = 2, True
        mid, body = p._cooldown(2, True)
        self.assertEqual((mid, struct.unpack_from('<I', body, 22)[0]), (1572, 2))

    def test_bot_ai15_ranges(self):
        with self._no_stat():
            a, c, p, (e1,), _ = self.make(enemy_count=1)
            p.position = PLAYER
            e1.position = (PLAYER[0] + 210, PLAYER[1])
            obs = dict(id=e1.id, pos=e1.position)
            dest = e1.position
            # Phase 1, 0 marks (range 192) -> no Space at 210.
            cands = bot_ai15.choices(p, {}, obs, [obs], dest, False, False, c())
            self.assertNotIn(2, [s for s, _, _ in cands])
            # Phase 3, 0 marks (range 400): 380 yes, 440 no.
            p.phase = 3; p.phase_end = c() + 5000
            obs3 = dict(id=e1.id, pos=(PLAYER[0] + 380, PLAYER[1]))
            self.assertIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs3, [obs3], obs3['pos'], False, False, c())])
            obs3_far = dict(id=e1.id, pos=(PLAYER[0] + 440, PLAYER[1]))
            self.assertNotIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs3_far, [obs3_far], obs3_far['pos'], False, False, c())])
            # Phase 4, 0 marks (range 600): 580 yes, 640 no.
            p.phase = 4; p.phase_end = c() + 5000
            obs4 = dict(id=e1.id, pos=(PLAYER[0] + 580, PLAYER[1]))
            self.assertIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs4, [obs4], obs4['pos'], False, False, c())])
            obs4_far = dict(id=e1.id, pos=(PLAYER[0] + 640, PLAYER[1]))
            self.assertNotIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs4_far, [obs4_far], obs4_far['pos'], False, False, c())])

            # 1 mark scales every phase by 1.125: 216 / 450 / 675.
            p._mark(e1, c())
            p.phase = 1; p.phase_end = 0
            self.assertIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs, [obs], dest, False, False, c())])
            p.phase = 3; p.phase_end = c() + 5000
            self.assertIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs3_far, [obs3_far], obs3_far['pos'], False, False, c())])
            obs3_over = dict(id=e1.id, pos=(PLAYER[0] + 460, PLAYER[1]))
            self.assertNotIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs3_over, [obs3_over], obs3_over['pos'], False, False, c())])
            p.phase = 4; p.phase_end = c() + 5000
            self.assertIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs4_far, [obs4_far], obs4_far['pos'], False, False, c())])
            obs4_over = dict(id=e1.id, pos=(PLAYER[0] + 690, PLAYER[1]))
            self.assertNotIn(2, [s for s, _, _ in bot_ai15.choices(p, {}, obs4_over, [obs4_over], obs4_over['pos'], False, False, c())])

    def _flights(self, arena, actor, template=361701):
        return [args[1][0] for _, _, cb, args in arena.pending
                if cb.__self__ is actor and cb.__name__ == '_event'
                and args[0] == 'flight' and args[1][0]['template'] == template]

    def _set_phase(self, p, clock, phase):
        p.phase = phase
        p.phase_end = clock() + 5000
        p.phase_gap = 0

    def test_plant_spear_scales_with_marks_and_counts_before_damage(self):
        with self._no_stat():
            for marks, expected in ((0, 400), (1, 450), (3, 550), (5, 650), (6, 650)):
                with self.subTest(marks=marks):
                    a, c, p, enemies, _ = self.make(enemy_count=max(2, marks + 2))
                    e_in, e_out = enemies[0], enemies[1]
                    for e in enemies[2:]:
                        e.position = (PLAYER[0] - 800, PLAYER[1])
                    for e in enemies[2:2 + marks]:
                        p._mark(e, c())
                    self.assertEqual(p._plant_range(c()), expected)
                    e_in.position = (PLAYER[0] + expected - 2, PLAYER[1])
                    e_out.position = (PLAYER[0] + expected + 2, PLAYER[1])
                    hp_in, hp_out = e_in.hp, e_out.hp
                    raw_hits = []
                    orig = p.damage

                    def track(raw, now, **kw):
                        if kw.get('target') is e_in:
                            raw_hits.append(raw)
                        return orig(raw, now, **kw)

                    p.damage = track
                    self._set_phase(p, c, 3)
                    t0 = c()
                    self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, t0))
                    pkts = self.step(a, c, PLANT_WINDUP)
                    fire_ev = [ev for ev in _skill_events(pkts) if ev[2] == PLANT_SKILL and ev[7] == 0][0]
                    self.assertAlmostEqual(math.dist((fire_ev[3], fire_ev[4]), (fire_ev[5], fire_ev[6])), expected, delta=1)
                    self.assertLess(e_in.hp, hp_in)
                    self.assertEqual(e_out.hp, hp_out)
                    self.assertEqual(raw_hits, [D(1500)])  # Damage unchanged: 150% of 1000.
                    self.assertEqual(e_in.active_buffs[(e_in.id, 361402)][1], t0 + PLANT_WINDUP + PLANT_KNOCKUP)

            # At 5 marks (radius 650), the fan angle stays 60 degrees.
            a, c, p, enemies, _ = self.make(enemy_count=7)
            e_in, e_out = enemies[0], enemies[1]
            for e in enemies[2:]:
                e.position = (PLAYER[0] - 800, PLAYER[1])
                p._mark(e, c())
            a_in, a_out = math.radians(28), math.radians(32)
            e_in.position = (PLAYER[0] + round(640 * math.cos(a_in)), PLAYER[1] + round(640 * math.sin(a_in)))
            e_out.position = (PLAYER[0] + round(640 * math.cos(a_out)), PLAYER[1] + round(640 * math.sin(a_out)))
            hp_in, hp_out = e_in.hp, e_out.hp
            self._set_phase(p, c, 3)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.step(a, c, PLANT_WINDUP)
            self.assertLess(e_in.hp, hp_in)
            self.assertEqual(e_out.hp, hp_out)

            # Marks that expire during the 300 ms windup are gone when the spear lands.
            a, c, p, (e_far, e_mark), _ = self.make(enemy_count=2)
            e_far.position = (PLAYER[0] + 448, PLAYER[1])
            e_mark.position = (PLAYER[0] - 800, PLAYER[1])
            p._buff(361403, c(), e_mark.id, duration=150)
            self.assertEqual(p._plant_range(c()), 450)
            hp_far = e_far.hp
            self._set_phase(p, c, 3)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.step(a, c, PLANT_WINDUP)
            self.assertEqual(e_far.hp, hp_far)

            # Marked foes killed by the slam itself still count because marks are read BEFORE damage.
            a, c, p, enemies, _ = self.make(enemy_count=6)
            for e in enemies[:5]:
                e.position = (PLAYER[0] + 100, PLAYER[1])
                e.hp = D(10)
                p._mark(e, c())
            e_edge = enemies[5]
            e_edge.position = (PLAYER[0] + 648, PLAYER[1])
            hp_edge = e_edge.hp
            self._set_phase(p, c, 3)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.step(a, c, PLANT_WINDUP)
            self.assertTrue(all(not e.alive for e in enemies[:5]))
            self.assertLess(e_edge.hp, hp_edge)

    def test_heavenly_eye_scales_range_and_hitbox_and_survives_checkpoint(self):
        with self._no_stat():
            for marks, fly_range, radius in (
                (0, 600, 54.0),
                (1, 675, 60.75),
                (3, 825, 74.25),
                (5, 975, 87.75),
                (6, 975, 87.75),
            ):
                with self.subTest(marks=marks):
                    # 1) Flight range boundary along the center ray (0 deg): max reach = fly_range + radius.
                    a, c, p, enemies, _ = self.make(enemy_count=max(2, marks + 2))
                    e_in, e_out = enemies[0], enemies[1]
                    for e in enemies[2:]:
                        e.position = (PLAYER[0] - 800, PLAYER[1])
                    for e in enemies[2:2 + marks]:
                        p._mark(e, c())
                    e_in.position = (PLAYER[0] + round(fly_range + radius - 2), PLAYER[1])
                    e_out.position = (PLAYER[0] + round(fly_range + radius + 2), PLAYER[1])
                    hp_in, hp_out = e_in.hp, e_out.hp
                    hits = []
                    orig = p.damage

                    def track(raw, now, **kw):
                        if kw.get('target') is e_in:
                            hits.append(raw)
                        return orig(raw, now, **kw)

                    p.damage = track
                    self._set_phase(p, c, 4)
                    self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
                    flights = self._flights(a, p)
                    self.assertEqual(len(flights), 3)
                    ctx = flights[0]['context']
                    expected_scale = ult_scale(marks)
                    self.assertEqual(ctx['scale'], expected_scale)
                    self.assertTrue(all(f['context'] is ctx for f in flights))
                    self.assertEqual(flights[0]['speed'], 800)  # Speed unchanged; flight time scales with range.
                    for f in flights:
                        self.assertAlmostEqual(math.dist(f['start'], f['end']), fly_range, delta=1)
                        self.assertAlmostEqual(f['finish'] - f['begin'], fly_range * 1000 / 800, delta=2)
                    # Removing all marks after launch must NOT shrink in-flight eyes.
                    for e in enemies[2:]:
                        e.remove_buff(361403, c())
                    self.assertEqual(p._marked_count(c()), 0)
                    self.step(a, c, 1500)
                    self.assertLess(e_in.hp, hp_in)
                    self.assertEqual(e_out.hp, hp_out)
                    self.assertEqual(hits[0], D(2000))  # Damage unchanged: 200% of 1000.

                    # 2) Lateral hitbox boundary outside the +15 deg ray.
                    a, c, p, enemies, _ = self.make(enemy_count=max(2, marks + 2))
                    e_in, e_out = enemies[0], enemies[1]
                    for e in enemies[2:]:
                        e.position = (PLAYER[0] - 800, PLAYER[1])
                    for e in enemies[2:2 + marks]:
                        p._mark(e, c())
                    ang = math.radians(15)
                    cx = PLAYER[0] + 300 * math.cos(ang)
                    cy = PLAYER[1] + 300 * math.sin(ang)
                    nx, ny = -math.sin(ang), math.cos(ang)
                    e_in.position = (round(cx + nx * (radius - 1.5)), round(cy + ny * (radius - 1.5)))
                    e_out.position = (round(cx + nx * (radius + 1.5)), round(cy + ny * (radius + 1.5)))
                    hp_in, hp_out = e_in.hp, e_out.hp
                    self._set_phase(p, c, 4)
                    self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
                    self.step(a, c, 1500)
                    self.assertLess(e_in.hp, hp_in)
                    self.assertEqual(e_out.hp, hp_out)

            # Checkpoint mid-flight preserves scale, flight range, and widened contact radius (87.75).
            a, c, p, enemies, _ = self.make(enemy_count=7)
            e_in, e_out = enemies[0], enemies[1]
            for e in enemies[2:]:
                e.position = (PLAYER[0] - 800, PLAYER[1])
                p._mark(e, c())
            e_in.position = (PLAYER[0] + round(975 + 87.75 - 2), PLAYER[1])
            e_out.position = (PLAYER[0] + round(975 + 87.75 + 2), PLAYER[1])
            hp_in, hp_out = e_in.hp, e_out.hp
            self._set_phase(p, c, 4)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, c()))
            self.step(a, c, 200)
            restored = restore_arena(a.state, dump_arena(a), clock=c)
            rp = restored.player
            r_in, r_out = restored.actors[e_in.id], restored.actors[e_out.id]
            r_flights = self._flights(restored, rp)
            self.assertEqual(len(r_flights), 3)
            self.assertEqual(r_flights[0]['context']['scale'], D('1.625'))
            self.assertIs(r_flights[1]['context'], r_flights[0]['context'])
            self.step(restored, c, 1500)
            self.assertLess(r_in.hp, hp_in)
            self.assertEqual(r_out.hp, hp_out)

    def test_mark_counts_robots_ignores_map_objects_and_other_erlang_marks(self):
        with self._no_stat():
            # Map 19 with tank_test=False keeps real RoboActions and MapObject barrels.
            clock = VirtualClock()
            state = dict(
                char_id=555, name='T', tank_id=10000087, tank_level=1,
                room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=False),
                battle=dict(scene_id=589),
                bots=[_bot(10000019, 2), _bot(10000019, 3)],
            )
            arena = BattleArena(state, clock=clock, rng=random.Random(7))
            arena.tick(clock.advance(3100))
            p = arena.player
            p.position, p.motion = PLAYER, None
            e_in, e_out = arena.actors[2], arena.actors[3]
            e_in.motion = e_out.motion = None
            e_in.max_hp = e_in.hp = e_out.max_hp = e_out.hp = D(10**6)
            enemy_robo = next(a for a in arena.actors.values() if isinstance(a, RoboActions) and a.camp != p.camp)
            ally_robo = next(a for a in arena.actors.values() if isinstance(a, RoboActions) and a.camp == p.camp)
            barrel = next(a for a in arena.actors.values() if a.info.get('map_object') and getattr(a, 'ordinary_obstacle', False))

            # MapObject cannot be marked, and even a forced buff entry is not counted.
            self.assertEqual(p._mark(barrel, clock()), [])
            arena.active_buffs[(barrel.id, 361403)] = (999999, clock() + 7000)
            barrel.buff_sources[361403] = p.id
            self.assertEqual(p._marked_count(clock()), 0)

            # Ally robot mark is not counted.
            arena.active_buffs[(ally_robo.id, 361403)] = (999998, clock() + 7000)
            ally_robo.buff_sources[361403] = p.id
            self.assertEqual(p._marked_count(clock()), 0)

            # Enemy RoboActions IS counted: range becomes 450 for plant and 675 for eye.
            enemy_robo.position, enemy_robo.motion = (PLAYER[0] - 700, PLAYER[1]), None
            p._mark(enemy_robo, clock())
            self.assertEqual(p._marked_count(clock()), 1)
            self.assertEqual(p._plant_range(clock()), 450)
            self.assertEqual(p._ult_range(4, clock()), 675)

            e_in.position = (PLAYER[0] + 448, PLAYER[1])
            e_out.position = (PLAYER[0] + 452, PLAYER[1])
            hp_in, hp_out = e_in.hp, e_out.hp
            self._set_phase(p, clock, 3)
            self.assertTrue(p.cast(2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, clock()))
            self.step(arena, clock, PLANT_WINDUP)
            self.assertLess(e_in.hp, hp_in)
            self.assertEqual(e_out.hp, hp_out)

            # Another ally Duong Tien's mark must NOT count for this Duong Tien.
            clock2 = VirtualClock()
            ally_erlang = _bot(10000087, 4)
            ally_erlang['side'] = 'allies'
            arena2 = BattleArena(dict(
                char_id=555, name='T', tank_id=10000087, tank_level=1,
                room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                battle=dict(scene_id=589), bots=[_bot(10000019, 2), ally_erlang],
            ), clock=clock2, rng=random.Random(7))
            arena2.tick(clock2.advance(3100))
            p2, foe2, other2 = arena2.player, arena2.actors[2], arena2.actors[4]
            other2._mark(foe2, clock2())
            self.assertTrue(foe2.has_buff(361403, clock2()))
            self.assertEqual(foe2.buff_sources.get(361403), other2.id)
            self.assertEqual(p2._marked_count(clock2()), 0)
            self.assertEqual(p2._ult_scale(clock2()), D(1))

    def test_kakashi_copied_erlang_ult_scales_only_from_own_marks(self):
        with self._no_stat():
            clock = VirtualClock()
            ally_erlang = _bot(10000087, 4)
            ally_erlang['side'] = 'allies'
            arena = BattleArena(dict(
                char_id=555, name='T', tank_id=10000055, tank_level=1,
                room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                battle=dict(scene_id=589),
                bots=[_bot(10000019, 2), _bot(10000019, 3), ally_erlang],
            ), clock=clock, rng=random.Random(7))
            arena.tick(clock.advance(3100))
            p, e_in, e_out, other = arena.player, arena.actors[2], arena.actors[3], arena.actors[4]
            p.position, p.motion = PLAYER, None
            for a in (e_in, e_out):
                a.motion = None
                a.max_hp = a.hp = D(10**6)
            p.borrow_serial = 1
            s = p.borrow_sessions[1] = dict(
                serial=1, tank=10000087, slot=2, generation=p.generation,
                used=False, copied_at=clock() - 999, cooldown=15000, form_state={},
            )
            p.borrowed = 1
            view = executor(p, 1)
            s['base_skill'] = view.native_slot(2)[0]
            s['base_basic'] = view.native_slot(0)[0]

            # Mark owned by another Duong Tien does NOT scale Kakashi's copy.
            other._mark(e_in, clock())
            self.assertEqual(view._ult_scale(clock()), D(1))
            # Mark owned by Kakashi DOES scale phase 3 (450) and phase 4 (675).
            view._mark(e_in, clock())
            self.assertEqual(view._ult_scale(clock()), D('1.125'))

            e_in.position = (PLAYER[0] + 448, PLAYER[1])
            e_out.position = (PLAYER[0] + 452, PLAYER[1])
            hp_in, hp_out = e_in.hp, e_out.hp
            view.phase = 3; view.phase_end = clock() + 5000; view.phase_gap = 0
            self.assertTrue(view.run('cast', 2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, clock()))
            self.step(arena, clock, PLANT_WINDUP + 500)
            self.assertLess(e_in.hp, hp_in)
            self.assertEqual(e_out.hp, hp_out)

            self.assertTrue(view.run('cast', 2, PLAYER, (PLAYER[0] + 400, PLAYER[1]), 0, clock()))
            flights = self._flights(arena, view)
            self.assertEqual(len(flights), 3)
            self.assertEqual(flights[0]['context']['scale'], D('1.125'))
            self.assertAlmostEqual(math.dist(flights[0]['start'], flights[0]['end']), 675, delta=1)


if __name__ == '__main__':
    unittest.main()
