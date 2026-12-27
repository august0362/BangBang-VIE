"""Duong Tien's Ba Vuong (3 s after an ultimate hit) and his E against Thuy Tinh's wall.

Run from the project root:
    python -X utf8 -B -m unittest tools.test_erlang_overlord -v
"""
import random
import unittest
from unittest.mock import patch

from tools.test_kakashi_copied_p5 import BattleArena, PLAYER, VirtualClock, _bot
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.erlang import OVERLORD, ErlangActions
from bangbang.persistence.battle_persistence import dump_arena, restore_arena

STUN, SLOW, KNOCK_UP = 361304, 361305, 361402


class Base(unittest.TestCase):
    def make(self, enemy=10000019):
        clock = VirtualClock()
        arena = BattleArena(dict(
            char_id=555, name='T', tank_id=10000087, tank_level=1,
            room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589), bots=[_bot(enemy, 2)]), clock=clock, rng=random.Random(7))
        arena.tick(clock.advance(3100))
        p, foe = arena.player, arena.actors[2]
        arena.actors = {p.id: p, foe.id: foe}
        for actor in (p, foe):
            actor.motion = None
            actor.max_hp = actor.hp = D(10**6)
        p.position = PLAYER
        foe.position = (PLAYER[0]+100, PLAYER[1])
        return arena, clock, p, foe

    def run_ms(self, arena, clock, ms):
        for _ in range(ms//20):
            arena.tick(clock.advance(20))


class OverlordTest(Base):
    def press(self, arena, clock, p, foe):
        foe.motion = p.motion = None
        p.position = PLAYER
        foe.position = (PLAYER[0]+100, PLAYER[1])
        self.assertTrue(p.cast(2, p.position, foe.position, 0, clock()))

    def test_every_phase_grants_three_seconds_and_a_miss_grants_nothing(self):
        for phase in (1, 2, 3, 4):
            for hit in (True, False):
                with self.subTest(phase=phase, hit=hit):
                    arena, clock, p, foe = self.make()
                    if phase > 1:
                        p.phase, p.phase_end, p.phase_gap = phase, clock()+5000, 0
                    foe.position = (PLAYER[0]+(100 if hit else 900), PLAYER[1])
                    self.assertTrue(p.cast(2, p.position, (PLAYER[0]+100, PLAYER[1]), 0, clock()))
                    self.run_ms(arena, clock, 400)
                    self.assertEqual(p.has_buff(OVERLORD, clock()), hit)
                    if hit:
                        end = p.active_buffs[p.id, OVERLORD][1]
                        self.assertTrue(clock()+2580 <= end <= clock()+3000)
                        self.run_ms(arena, clock, 3000)
                        self.assertFalse(p.has_buff(OVERLORD, clock()))

    def test_the_next_hit_refreshes_it(self):
        arena, clock, p, foe = self.make()
        self.press(arena, clock, p, foe)
        self.run_ms(arena, clock, 1000)
        first = p.active_buffs[p.id, OVERLORD][1]
        self.press(arena, clock, p, foe)
        self.run_ms(arena, clock, 200)
        self.assertGreater(p.active_buffs[p.id, OVERLORD][1], first+800)

    def test_control_lasts_a_quarter_less(self):
        for template in (SLOW, KNOCK_UP):
            arena, clock, p, foe = self.make()
            with patch.object(ErlangActions, 'overlord_resists', lambda *_: False):
                p._buff(OVERLORD, clock())
                foe._buff(template, clock(), p.id, duration=1000)
            self.assertEqual(p.active_buffs[p.id, template][1]-clock(), 750)
        arena, clock, p, foe = self.make()
        foe._buff(SLOW, clock(), p.id, duration=1000)
        self.assertEqual(p.active_buffs[p.id, SLOW][1]-clock(), 1000)

    def test_thirty_percent_of_attacks_do_not_control(self):
        arena, clock, p, foe = self.make()
        self.assertFalse(any(p.cc_immune(clock()+i) for i in range(500)))
        p._buff(OVERLORD, clock(), duration=10**6)
        blocked = 0
        for i in range(4000):
            arena.damage_context = (foe.id, foe.generation, 0, i)
            first = p.cc_immune(clock())
            self.assertEqual(first, p.cc_immune(clock(), slow=True), 'one attack, one answer')
            blocked += first
        arena.damage_context = None
        self.assertAlmostEqual(blocked/4000, .30, delta=.03)

    def test_a_resisted_attack_applies_neither_stun_nor_slow(self):
        arena, clock, p, foe = self.make()
        p._buff(OVERLORD, clock())
        with patch.object(ErlangActions, 'overlord_resists', lambda *_: True):
            self.assertEqual(foe._buff(KNOCK_UP, clock(), p.id), [])
            self.assertEqual(foe._buff(SLOW, clock(), p.id), [])

    def test_buff_survives_a_checkpoint(self):
        arena, clock, p, foe = self.make()
        p._buff(OVERLORD, clock())
        copy = restore_arena(arena.state, dump_arena(arena), clock=clock)
        self.assertTrue(copy.player.has_buff(OVERLORD, clock()))


class WaterWallTest(Base):
    def wall(self):
        arena, clock, p, foe = self.make(10000079)
        foe.position = (PLAYER[0]+500, PLAYER[1])
        center = (PLAYER[0]+250, PLAYER[1])
        foe._create_wall(foe.position, center, D(1), clock())
        self.assertTrue(arena.water_rects(clock()))
        return arena, clock, p, foe, center

    def test_e_runs_through_and_the_blink_lands_behind_the_wall(self):
        arena, clock, p, foe, center = self.wall()
        hp = foe.hp
        self.assertTrue(p.cast(1, p.position, foe.position, 0, clock()))
        dog = p.dog
        self.run_ms(arena, clock, 800)
        self.assertIs(p.dog, dog, 'the wall must not stop the run')
        self.assertLess(foe.hp, hp, 'the run hits the enemy behind the wall')
        self.assertTrue(arena.water_rects(clock()))
        self.assertTrue(p.cast(1, p.position, foe.position, 0, clock()))
        self.run_ms(arena, clock, 100)
        self.assertGreater(p.position[0], center[0]+36)

    def test_the_wall_still_stops_his_basic_attack(self):
        arena, clock, p, foe, _ = self.wall()
        hp = foe.hp
        self.assertTrue(p.cast(0, p.position, foe.position, 0, clock()))
        self.run_ms(arena, clock, 1500)
        self.assertEqual(foe.hp, hp)


if __name__ == '__main__':
    unittest.main()
