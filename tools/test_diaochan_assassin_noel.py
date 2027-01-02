"""Battle and packet regressions for Diao Chan, Assassin and Noel."""
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ichigo_assassin_rules import Base
from bangbang.engine.combat_math import D
from bangbang.gameplay.modes.pvp import pk_rules


class ArenaTest(Base):
    def add_actor(self, ident, camp=2, **fields):
        info = dict(self.target.info, object_id=ident, acct_id=1000+ident, **fields)
        actor = type(self.target)(self.arena, ident, info, camp, self.target.position)
        self.arena.actors[ident] = actor
        return actor


class FanTest(ArenaTest):
    tank_id = 10000074

    def launch(self, e=6000, r=8000):
        self.start = self.now()
        self.player.cooldowns.update({1:self.start+e, 10:self.start+r})
        self.assertTrue(self.cast(2, 980))
        self.tick(100)

    def deadlines(self):
        return tuple(self.player.cooldowns[s]-self.start for s in (1, 10))

    def fans(self):
        return [args[1][0] for _,_,_,args in self.arena.pending if args and args[0]=='flight']

    def test_three_fans_both_legs_still_damage_and_mark(self):
        self.launch()
        self.tick(120)
        self.assertEqual(self.deadlines(), (5160, 7600))
        self.assertTrue(self.target.has_buff(348113, self.now()))
        hp = self.target.hp
        self.tick(2500)
        self.assertLess(self.target.hp, hp)
        self.assertTrue(self.target.has_buff(348111, self.now()))  # sixth hit after mark burst
        self.assertEqual(self.deadlines(), (5160, 7600))
        self.tick(400)
        self.launch()
        self.tick(120)
        self.assertEqual(self.deadlines(), (5160, 7600))

    def test_return_only_after_missing_outbound(self):
        self.target.position = (600, 900)
        self.launch()
        self.tick(850)
        self.assertEqual(self.deadlines(), (6000, 8000))
        self.target.position = (600, 540)
        self.tick(1900)
        self.assertEqual(self.deadlines(), (5160, 7600))

    def test_cdr_full_cooldowns_and_ready_floor(self):
        self.launch(2000, 250)
        with patch.object(self.player, 'skill_cooldown', side_effect=lambda ms, slot: ms*3//4):
            self.tick(40)
        self.assertEqual(self.deadlines(), (1370, 140))

    def test_two_fans_one_enemy(self):
        self.launch()
        fans = self.fans()
        self.assertEqual(len(fans), 3)
        for fan in fans[:2]:
            self.player._impact(fan, self.target, self.now())
        self.assertTrue(self.target.has_buff(348112, self.now()))
        self.assertEqual(self.deadlines(), (5160, 7600))

    def test_five_six_and_seven_enemies(self):
        for ident, fields in enumerate((dict(npc_template=101), dict(npc_template=102, owner=2),
                                        dict(npc_template=103, robo=True), {}, {}, {}), 3):
            self.add_actor(ident, **fields)
        self.launch()
        # Process contacts in order, observing the thresholds within one cast.
        fan = self.fans()[0]
        for ident in range(2, 9):
            target = self.arena.actors[ident]
            hp = target.hp
            self.player._impact(fan, target, self.now())
            self.assertLess(target.hp, hp)
            n = ident-1
            self.assertEqual(self.deadlines(), (6000-min(4800, n*840), 8000-min(2400, n*400)))


class AssassinTest(ArenaTest):
    tank_id = 10000048

    def setUp(self):
        super().setUp()
        self.player.r_count = 0
        self.player.cooldowns[1] = self.now()+9000

    def assert_reward(self, charges, remaining, speed=False):
        self.assertEqual(self.player.r_count, charges)
        self.assertEqual(max(0, self.player.cooldowns[1]-self.now()), remaining)
        self.assertEqual(self.player.has_buff(322113, self.now()), speed)

    def test_delayed_mark_kills_bot(self):
        p = self.player
        p._mark(self.target, D(100), p.generation, self.now())
        self.target.hp = D(10)
        self.tick(3000)
        self.assertFalse(self.target.alive)
        self.assert_reward(2, 0, True)

    def test_delayed_damage_outside_deal(self):
        self.player.damage(D(10**6), self.now(), target=self.target, periodic=True)
        self.assertFalse(self.target.alive)
        self.assert_reward(2, 0, True)

    def test_player_kill_resets_both_slots(self):
        self.arena.human_states[self.target.id] = self.arena.state
        self.player.cooldowns[10] = self.now()+2000
        self.player._deal(10**6, self.target, self.now(), self.player.generation)
        self.assertEqual(self.player.cooldowns[10], 0)
        self.assert_reward(2, 0, True)

    def test_previous_life_cannot_earn_kill(self):
        p = self.player
        p._deal(10**6, self.target, self.now(), p.generation-1)
        self.assertFalse(self.target.alive)
        self.assert_reward(0, 9000)

    def test_minion_summon_robot_and_building(self):
        for ident, fields in enumerate(({}, dict(owner=2), dict(robo=True), dict(map_object=True)), 3):
            with self.subTest(fields=fields):
                target = self.add_actor(ident, npc_template=101, **fields)
                self.player._deal(10**6, target, self.now(), self.player.generation)
                self.assertFalse(target.alive)
                self.assert_reward(0, 9000)

    def assist(self, elapsed):
        ally = self.add_actor(3, camp=1)
        pk_rules.initialize(self.arena, self.now())
        for _ in range(2):
            self.player._deal(50, self.target, self.now(), self.player.generation)
        self.tick(elapsed)
        ally.damage(D(10**6), self.now(), target=self.target)
        self.assertFalse(self.target.alive)
        return self.arena.pk['stats'][self.player.id][3]

    def test_two_hits_one_assist_at_kda_limit(self):
        self.assertEqual(self.assist(7000), 1)
        self.assert_reward(1, 1000)

    def test_assist_caps_and_ready_e(self):
        self.player.r_count = 2
        self.player.cooldowns[1] = 0
        self.assertEqual(self.assist(1000), 1)
        self.assert_reward(2, 0)

    def test_expired_contribution(self):
        self.assertEqual(self.assist(7001), 0)
        self.assert_reward(0, 1999)


class NoelTest(ArenaTest):
    tank_id = 10000054

    def box(self):
        self.player._box_hit(dict(source_generation=self.player.generation), self.target, self.now())
        packets = self.tick(830)
        durations = {}
        for opcode, body in packets:
            if opcode==1558:
                _,template,_,_,_,duration = struct.unpack('<IIIBII', body)
                if 329303<=template<=329306:
                    durations[template] = duration
        self.assertEqual(durations, dict.fromkeys(range(329303,329307), 4000))
        return self.arena.actors[self.target.noel_box]

    def test_timed_release(self):
        self.target.cooldowns[1] = self.now()+5830
        box = self.box()
        self.assertEqual(box.end, self.now()+4000)
        self.tick(3999)
        self.assertEqual(self.target.noel_box, box.id)
        self.tick(1)
        self.assertIsNone(self.target.noel_box)
        self.assertFalse(box.alive)
        self.assertEqual(self.target.cooldowns[1], self.now()+5000)

    def test_destroyed_early(self):
        box = self.box()
        self.tick(500)
        box.commit_hp(D(0), self.now())
        self.assertIsNone(self.target.noel_box)
        for template in (329304,329305,329306):
            self.assertFalse(self.target.has_buff(template, self.now()))
        self.tick(3500)
        self.assertIsNone(self.target.noel_box)


if __name__ == '__main__':
    unittest.main()
