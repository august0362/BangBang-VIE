"""Quan Vu: Space executes at 25% HP; only that execution heals him."""
import struct
import unittest

from tools.test_kakashi_copied_p5 import P5Base, PLAYER
from bangbang.engine.combat_math import D


class QuanVuTest(P5Base):
    def battle(self, hp=100000):
        arena, clock, actor, foe, _ = self.make(56, 2, copy=False, target_hp=hp, extra_bots=(10000019, 10000019))
        # Keep the map's turrets and idle bots out of the fight.
        arena.actors = {i: arena.actors[i] for i in arena.pk['stats']}
        for i in (3, 4):
            arena.actors[i].position, arena.actors[i].motion = (PLAYER[0] + 900, PLAYER[1]), None
        arena.actors[2].info['stationary'] = True
        for bot in list(arena.actors.values())[1:]:
            bot.cooldowns = {slot: 2**60 for slot in bot.cooldowns}
            bot._speed = lambda now: 0
        actor.hp = D(5000)
        return arena, clock, actor, foe

    def kill(self, clock, actor, foe):
        actor.damage(D(10**6), clock(), target=foe, school='true')
        self.assertFalse(foe.alive)

    def test_execute_threshold_is_25_percent(self):
        for share, dies in ((D('.249'), True), (D('.251'), False)):
            arena, clock, actor, foe = self.battle()
            foe.hp = foe.max_hp * share
            actor._space_hit(actor.position, clock(), foe)
            self.assertEqual(foe.alive, not dies, share)

    def test_execution_heals_a_quarter_of_missing_hp(self):
        arena, clock, actor, foe = self.battle()
        foe.hp = foe.max_hp * D('.2')
        actor._space_hit(actor.position, clock(), foe)
        self.assertEqual(actor.hp, 6250)
        self.step(arena, clock, 2500)
        self.assertEqual(actor.hp, 6250)

    def test_other_kills_do_not_heal(self):
        arena, clock, actor, foe = self.battle()
        self.kill(clock, actor, foe)
        self.step(arena, clock, 2500)
        self.assertEqual(actor.hp, 5000)


if __name__ == '__main__':
    unittest.main()
