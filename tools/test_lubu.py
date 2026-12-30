"""Quỷ Thần through arena input, damage credit and cooldown packets."""
import struct
import unittest

from tools.test_kakashi_copied_p5 import D, P5Base, PLAYER
from bangbang.network.combat_codecs import scene


class LuBuUltimateTest(P5Base):
    def battle(self, *, copy=False, hp=100000, second_dist=500, mp=None, aim=150, ally=False):
        arena, clock, actor, enemy, slot = self.make(
            75, 2, copy=copy, target_hp=hp, extra_bots=(10000019,) * (2 if ally else 1))
        other = arena.actors[3]
        # Keep the map's turrets from killing the target during the wind-up.
        arena.actors = {i: arena.actors[i] for i in arena.pk['stats']}
        if ally:
            arena.actors[4].camp = actor.camp
        other.position, other.motion = (PLAYER[0] + second_dist, PLAYER[1]), None
        other.hp = other.max_hp = D(100000)
        actor.mp = int(actor.stats['iMp']) if mp is None else mp
        self.assertTrue(self.cast(arena, slot, PLAYER[0] + aim))
        self.step(arena, clock, 1000)
        return arena, clock, actor, enemy, other

    @staticmethod
    def finish(actor, target, now):
        return actor.damage(D(10**7), now, target=target, school='true')[0]

    def test_two_lethal_landings_enable_a_third_cast(self):
        arena, clock, actor, enemy, other = self.battle(hp=1, mp=50)
        self.assertFalse(enemy.alive)
        self.assertEqual(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, 50)
        other.hp = D(1)
        self.assertTrue(self.cast(arena, 2, PLAYER[0] + 500, target=3))
        self.assertEqual(actor.mp, 0)
        self.step(arena, clock, 1000)
        self.assertFalse(other.alive)
        self.assertEqual(actor.cooldowns[2], clock())
        # 50 refunded plus the normal five-second regen tick.
        self.assertEqual(actor.mp, 60)
        self.assertTrue(self.cast(arena, 2, PLAYER[0] + 150, target=0))
        self.assertEqual(actor.mp, 10)

    def test_refund_from_empty_mp_reaches_client_before_space_is_ready(self):
        arena, clock, actor, enemy, _ = self.battle(mp=50)
        self.assertEqual(actor.mp, 0)
        packets = self.finish(actor, enemy, clock())
        self.assertEqual(actor.mp, 50)
        refund = scene(mp=(struct.pack('<Ii', actor.id, 50),))
        self.assertLess(packets.index(refund), packets.index(actor._cooldown(2)))
        self.assertTrue(self.cast(arena, 2, PLAYER[0] + 500, target=3))
        self.assertEqual(actor.mp, 0)

    def test_refund_adds_fifty_without_overflow(self):
        for remaining, expected in ((17, 67), (80, 100)):
            with self.subTest(remaining=remaining):
                _, clock, actor, enemy, _ = self.battle()
                actor.mp = remaining
                self.finish(actor, enemy, clock())
                self.assertEqual(actor.mp, expected)

    def test_kill_window_starts_at_landing_and_updates_only_space(self):
        for delay in (2999, 3000, 3001):
            with self.subTest(delay=delay):
                arena, clock, actor, enemy, _ = self.battle()
                self.assertLess(enemy.hp, enemy.max_hp)
                self.step(arena, clock, delay)
                before = dict(actor.cooldowns)
                mp = actor.mp
                packets = self.finish(actor, enemy, clock())
                self.assertFalse(enemy.alive)
                if delay <= 3000:
                    before[2] = clock()
                    self.assertIn(actor._cooldown(2), packets)
                self.assertEqual(actor.cooldowns, before)
                self.assertEqual(actor.mp, 100 if delay <= 3000 else mp)

    def test_can_kill_a_different_tank_even_after_missing_everyone(self):
        for aim in (150, -120):
            with self.subTest(aim=aim):
                arena, clock, actor, enemy, other = self.battle(aim=aim, mp=50)
                self.assertEqual(enemy.hp < enemy.max_hp, aim == 150)
                self.assertEqual(other.hp, other.max_hp)
                self.step(arena, clock, 500)
                self.finish(actor, other, clock())
                self.assertFalse(other.alive)
                self.assertEqual(actor.cooldowns[2], clock())
                self.assertEqual(actor.mp, 50)

    def test_missed_ultimate_then_enhanced_basic_kill(self):
        arena, clock, actor, enemy, _ = self.battle(aim=-120, mp=50, hp=1)
        self.assertEqual(enemy.hp, 1)
        self.assertEqual(actor.mp, 0)
        self.assertTrue(self.cast(arena, 0, enemy.position[0]))
        self.step(arena, clock, 800)
        self.assertFalse(enemy.alive)
        self.assertLessEqual(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, 65)  # 50 for the kill and 15 for the enhanced hit.
        self.assertTrue(self.cast(arena, 2, PLAYER[0] + 150, target=0))

    def test_assist_gives_mp_only_and_does_not_consume_the_kill_reward(self):
        arena, clock, actor, enemy, other = self.battle(ally=True, mp=50)
        end = actor.cooldowns[2]
        packets = self.finish(arena.actors[4], enemy, clock())
        self.assertEqual(arena.pk['stats'][actor.id][3], 1)
        self.assertEqual(actor.mp, 25)
        self.assertIn(scene(mp=(struct.pack('<Ii', actor.id, 25),)), packets)
        self.assertEqual(actor.cooldowns[2], end)
        self.finish(actor, other, clock())
        self.assertEqual(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, 75)

    def test_assist_window_uses_landing_time_and_requires_scoreboard_credit(self):
        for aim, delay, assists, reward in ((150, 3000, 1, 25), (150, 3001, 1, 0), (-120, 500, 0, 0)):
            with self.subTest(aim=aim, delay=delay):
                arena, clock, actor, enemy, ally = self.battle(aim=aim, mp=50)
                ally.camp = actor.camp
                self.step(arena, clock, delay)
                mp, end = actor.mp, actor.cooldowns[2]
                self.finish(ally, enemy, clock())
                self.assertEqual(arena.pk['stats'][actor.id][3], assists)
                self.assertEqual(actor.mp, mp + reward)
                self.assertEqual(actor.cooldowns[2], end)

    def test_each_assist_gives_25_up_to_max_mp(self):
        arena, clock, actor, enemy, other = self.battle(ally=True, second_dist=200)
        actor.mp = 60
        self.finish(arena.actors[4], enemy, clock())
        self.assertEqual(actor.mp, 85)
        self.finish(arena.actors[4], other, clock())
        self.assertEqual(arena.pk['stats'][actor.id][3], 2)
        self.assertEqual(actor.mp, 100)
        self.assertGreater(actor.cooldowns[2], clock())

    def test_lethal_landing_then_assist_on_another_tank(self):
        arena, clock, actor, enemy, other = self.battle(ally=True, hp=1, second_dist=200, mp=50)
        self.assertFalse(enemy.alive)
        self.assertEqual(actor.mp, 50)
        ready = actor.cooldowns[2]
        self.step(arena, clock, 500)
        self.finish(arena.actors[4], other, clock())
        self.assertEqual(arena.pk['stats'][actor.id][3], 1)
        self.assertEqual(actor.mp, 75)
        self.assertEqual(actor.cooldowns[2], ready)

    def test_npc_kill_does_not_reset(self):
        _, clock, actor, _, other = self.battle()
        other.info['npc_template'] = 2101
        self.finish(actor, other, clock())
        self.assertFalse(other.alive)
        self.assertGreater(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, 50)

    def test_new_landing_has_its_own_three_seconds(self):
        arena, clock, actor, enemy, other = self.battle(mp=50)
        self.step(arena, clock, 2500)
        self.finish(actor, enemy, clock())
        self.assertTrue(self.cast(arena, 2, PLAYER[0] + 500, target=3))
        self.step(arena, clock, 3900)
        before = actor.mp
        self.finish(actor, other, clock())
        self.assertEqual(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, before + 50)

    def test_multiple_victims_grant_only_one_reset(self):
        arena, clock, actor, enemy, other = self.battle(second_dist=200, mp=50)
        self.assertLess(other.hp, other.max_hp)
        self.finish(actor, other, clock())
        self.assertEqual(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, 50)
        self.finish(actor, enemy, clock())
        self.assertEqual(actor.cooldowns[2], clock())
        self.assertEqual(actor.mp, 50)

    def test_kakashi_copy_does_not_reset_his_own_ultimate(self):
        _, clock, actor, enemy, _ = self.battle(copy=True, hp=1)
        self.assertFalse(enemy.alive)
        self.assertIsNone(actor.borrowed)
        self.assertEqual(actor.cooldowns[2], 0)


if __name__ == '__main__':
    unittest.main()
