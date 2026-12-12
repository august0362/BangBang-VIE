"""Dark Knight rework: 5-stack poison (HP%/heal cut/armor cut), 5% lifesteal, 6.5s stealth cooldown.

Run from the project root:  python tools/test_darkknight_rework.py
"""
import random
import struct
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine import battle_runtime
from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks import darkknight

PLAYER = (500, 540)
POISON = (305100, 305101, 305102)


class DarkKnightBase(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=10000030, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=10000019, tank_level=1, name='Opponent', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player = self.arena.player
        self.player.position = PLAYER
        self.target = self.arena.bot
        self.target.position = (600, 540)
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()
        self.addCleanup(map_tick.stop)
        self.assertIsInstance(self.player, darkknight.DarkKnightActions)

    def now(self):
        return self.clock()

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def cast(self, slot, x, y=540):
        request = struct.pack('<IIBhh', self.arena.scene_id, 0, slot, x, y)
        return self.arena.handle_for(self.player.id, 503, request)

    def poison(self, times=1):
        packets = []
        for _ in range(times):
            packets = self.player._poison(self.target, self.now(), self.player.generation)
        return packets

    def heal_ratio(self, actor, amount=Decimal(100)):
        actor.hp = actor.max_hp / 2
        before = actor.hp
        actor.restore_hp(amount, self.now())
        return (actor.hp - before) / amount


class PoisonStacksTest(DarkKnightBase):
    def test_one_to_five_stacks_and_hud_count(self):
        for n in range(1, 6):
            packets = self.poison()
            self.assertEqual(self.target.dark_poison_stacks(self.now()), n)
            template = POISON[min(n, 3) - 1]
            self.assertTrue(self.target.has_buff(template, self.now()))
            active = [t for t in POISON if self.target.has_buff(t, self.now())]
            self.assertEqual(active, [template], 'exactly one poison tier at a time')
            adds = [struct.unpack('<IIIBII', body) for op, body in packets if op == 1558
                    and struct.unpack('<IIIBII', body)[1] == template]
            self.assertEqual(adds[-1][3], n, 'S1558 carries the real stack count')
        self.poison()  # 6th application caps at 5.
        self.assertEqual(self.target.dark_poison_stacks(self.now()), 5)

    def test_tick_damage_per_stack(self):
        for n in (1, 3, 5):
            self.target.hp = self.target.max_hp
            self.player.poisons.clear()
            for t in POISON:
                self.target.remove_buff(t, self.now())
            self.poison(n)
            raws = []
            real = self.player._deal
            with patch.object(self.player, '_deal', side_effect=lambda raw, *a, **k: raws.append(raw) or real(raw, *a, **k)):
                self.tick(1000)
            self.assertEqual(raws, [self.target.max_hp * Decimal('.006') * n])

    def test_refresh_at_max_stacks_and_expiry(self):
        self.poison(5)
        self.tick(2500)
        self.poison()  # Refresh at 5 stacks.
        self.assertEqual(self.target.dark_poison_stacks(self.now()), 5)
        self.tick(2000)  # 4.5s after the first stack: alive only thanks to refresh.
        self.assertEqual(self.target.dark_poison_stacks(self.now()), 5)
        self.tick(1200)  # 3.2s after refresh.
        now = self.now()
        self.assertEqual(self.target.dark_poison_stacks(now), 0)
        self.assertFalse(any(self.target.has_buff(t, now) for t in POISON))
        hp = self.target.hp
        self.tick(2000)
        self.assertEqual(self.target.hp, hp, 'no ticks after expiry')
        self.assertEqual(self.player.poisons, {})
        self.assertEqual(self.heal_ratio(self.target), 1, 'no heal cut after expiry')

    def test_heal_reduction_per_stack_and_shared_pool(self):
        self.assertEqual(self.heal_ratio(self.target), 1)
        for n in range(1, 6):
            self.poison()
            self.assertEqual(self.heal_ratio(self.target), 1 - Decimal('.1') * n)
        # Space's 30% pool does not stack on top of poison: max(30%, 50%) = 50%.
        self.player._buff(305301, self.now(), self.target.id)
        self.assertEqual(self.heal_ratio(self.target), Decimal('.5'))

    def test_armor_reduction_per_stack(self):
        seen = []
        real = battle_runtime.damage_amount

        def spy(*args, **kwargs):
            seen.append(kwargs['reduction_pct'])
            return real(*args, **kwargs)

        with patch.object(battle_runtime, 'damage_amount', side_effect=spy):
            for n in (0, 1, 5):
                if n:
                    self.poison(n - self.target.dark_poison_stacks(self.now()))
                self.player.damage(100, self.now(), target=self.target, school='physical')
            self.player.damage(100, self.now(), target=self.target, school='energy')
        self.assertEqual(seen, [0, Decimal('.07'), Decimal('.35'), 0])


class LifestealTest(DarkKnightBase):
    def test_lifesteal_on_hit_and_respects_heal_cut(self):
        self.player.hp = self.player.max_hp / 2
        t_hp, p_hp = self.target.hp, self.player.hp
        self.player._deal(Decimal(400), self.target, self.now(), Decimal(0), basic=True)
        lost = t_hp - self.target.hp
        self.assertGreater(lost, 0)
        self.assertAlmostEqual(self.player.hp - p_hp, lost * Decimal('.05'), delta=Decimal('.001'))
        # Healing reduction on Dark Knight cuts the lifesteal too.
        self.target._buff(305301, self.now(), self.player.id)
        t_hp, p_hp = self.target.hp, self.player.hp
        self.player._deal(Decimal(400), self.target, self.now(), Decimal(0), basic=True)
        lost = t_hp - self.target.hp
        self.assertAlmostEqual(self.player.hp - p_hp, lost * Decimal('.05') * Decimal('.7'), delta=Decimal('.001'))

    def test_lifesteal_on_poison_tick(self):
        self.poison(5)
        self.player.hp = self.player.max_hp / 2
        t_hp, p_hp = self.target.hp, self.player.hp
        self.tick(1000)
        lost = t_hp - self.target.hp
        self.assertGreater(lost, 0)
        self.assertAlmostEqual(self.player.hp - p_hp, lost * Decimal('.05'), delta=Decimal('.001'))


class StealthCooldownTest(DarkKnightBase):
    def test_cooldown_starts_when_stealth_ends(self):
        self.cast(1, 600)
        self.assertTrue(self.player.has_buff(305202, self.now()))
        self.assertEqual(self.player.cooldowns[1], self.now() + 5000 + 6500, 'finite countdown while stealthed')
        self.assertEqual(self.player.cast(1, (500, 540), (600, 540), 0, self.now()), [], 'no recast while stealthed')
        self.tick(5000)
        self.assertFalse(self.player.has_buff(305202, self.now()))
        self.assertEqual(self.player.cooldowns[1] - self.now(), self.player.skill_cooldown(6500, 1))
        self.assertEqual(self.player.skill_cooldown(6500, 1), 6500)

    def test_cooldown_after_breaking_stealth(self):
        self.cast(1, 600)
        self.tick(1000)
        self.player.cooldowns[0] = 0
        self.cast(0, 700)  # Attacking breaks stealth.
        self.assertFalse(self.player.has_buff(305202, self.now()))
        self.assertEqual(self.player.cooldowns[1], self.now() + 6500)
        self.assertFalse(self.player.has_buff(305201, self.now()), '25% pen ends with stealth')



class DartAimTest(DarkKnightBase):
    def test_r_darts_follow_the_latest_mouse_reply(self):
        shots = []
        original = self.player.shoot
        def record(template, start, dest, *args, **kwargs):
            if template == 305411:
                shots.append((start, dest))
            return original(template, start, dest, *args, **kwargs)
        self.player.shoot = record
        self.player.cooldowns[10] = 0
        self.cast(10, 700)
        self.assertIsNotNone(self.player.channel)
        self.tick(darkknight.DART_FIRST_MS)
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0][1][1], 540)  # First dart: the cast direction (right).
        packets = self.tick(darkknight.DART_INTERVAL_MS - darkknight.DART_AIM_LEAD_MS)
        self.assertIn('1590', repr(packets))  # Mouse request before the second dart.
        reply = struct.pack('<Ihhhh', self.arena.scene_id, *PLAYER, PLAYER[0], PLAYER[1] + 300)
        self.arena.handle_for(self.player.id, 510, reply)
        self.tick(darkknight.DART_AIM_LEAD_MS)
        self.assertEqual(len(shots), 2)
        start, dest = shots[1]
        self.assertEqual(dest[0], start[0])  # Second dart: straight down toward the mouse.
        self.assertGreater(dest[1], start[1])
        reach = self.player.channel['reach']
        self.assertAlmostEqual(dest[1] - start[1], reach, delta=1)
        self.tick(1000)
        self.assertEqual(len(shots), 5)
        self.assertIsNone(self.player.channel)

if __name__ == '__main__':
    unittest.main()
