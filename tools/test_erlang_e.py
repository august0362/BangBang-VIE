"""Duong Tien E: the run reaches the map edge and longer blinks hit harder.

Run from the project root:
    python -m unittest tools.test_erlang_e -v
"""
import math
import random
import unittest

from tools.test_kakashi_copied_p5 import BattleArena, PLAYER, VirtualClock, _bot
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.erlang import blink_ratio, dog_run


class ErlangE(unittest.TestCase):
    def run_ticks(self, arena, clock, ms):
        for _ in range(ms // 20):
            arena.tick(clock.advance(20))

    def duong_tien(self):
        clock = VirtualClock()
        arena = BattleArena(dict(
            char_id=555, name='T', tank_id=10000087, tank_level=1,
            room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589), bots=[_bot(10000019, 2)]), clock=clock, rng=random.Random(4))
        arena.tick(clock.advance(3100))
        p, target = arena.player, arena.actors[2]
        p.position, p.motion = PLAYER, None
        target.motion = None
        target.max_hp = target.hp = D(10**6)
        return arena, clock, p, target

    def test_run_length(self):
        self.assertEqual(dog_run((100, 500), (200, 500), 2400, 2400), 2300)
        self.assertEqual(dog_run((1500, 500), (1400, 500), 2400, 2400), 1500)
        self.assertAlmostEqual(dog_run((0, 0), (10, 10), 2400, 2400), 2400 * math.sqrt(2))
        self.assertEqual(dog_run((2390, 500), (2400, 500), 2400, 2400), 720)

    def test_ratio(self):
        self.assertEqual(blink_ratio(0), D('2.29'))
        self.assertEqual(blink_ratio(720), D('3.435'))
        self.assertEqual(blink_ratio(1440), D('4.58'))
        self.assertEqual(blink_ratio(3000), D('4.58'))

    def blink(self, wait):
        arena, clock, p, target = self.duong_tien()
        self.assertEqual(type(p).__name__, 'ErlangActions')
        y = PLAYER[1]
        target.position = (PLAYER[0], y - 400)
        self.assertTrue(p.cast(1, p.position, (PLAYER[0] + 100, y), 0, clock()))
        dog = p.dog
        self.assertEqual(dog['end'][0], arena.geometry.width)
        self.assertTrue(p.has_buff(361201, dog['finish'] - 1))
        self.run_ticks(arena, clock, wait)
        self.assertIs(p.dog, dog)
        hits = []
        real = p._hit

        def record(victim, raw, power, *args, **kwargs):
            # The dog's own 112% contact also lands here; keep only the blink on the target.
            if victim is target and raw / power != D('1.12'):
                hits.append(raw / power)
            return real(victim, raw, power, *args, **kwargs)
        p._hit = record
        before = p.position_at(clock())
        self.assertTrue(p.cast(1, before, (PLAYER[0] + 100, y), 0, clock()))
        target.position, target.motion = (PLAYER[0] + round(.72 * (wait + 50)), y), None
        self.run_ticks(arena, clock, 100)
        self.assertEqual(len(hits), 1)
        jump = math.dist(before, p.position_at(clock()))
        self.run_ticks(arena, clock, 6000)
        self.assertIsNone(p.dog)
        self.assertFalse(p.has_buff(361201, clock()))
        return jump, hits[0]

    def test_far_blink_hits_harder(self):
        near, weak = self.blink(300)
        far, strong = self.blink(2000)
        self.assertGreater(far, 1200)
        self.assertGreater(strong, weak)
        self.assertAlmostEqual(float(strong), float(blink_ratio(far)), places=3)
        self.assertAlmostEqual(float(weak), float(blink_ratio(near)), places=3)


if __name__ == '__main__':
    unittest.main()
