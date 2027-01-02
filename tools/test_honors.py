"""Assists, support points and MVP (bangbang.gameplay.modes.pvp.honors)."""
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_diaochan_assassin_noel import ArenaTest
from test_match_rules import make_arena
from bangbang.engine.combat_math import D
from bangbang.gameplay.modes.pvp import death_mode, honors, pk_rules
from bangbang.services.match_rewards import compute_is_mvp

STUN, SLOW, HASTE = 301411, 301412, 510110
CAPTAIN = 10000031


def board(rows, map_id=19, winner=1, **pk):
    """rows: {id: (camp, kills, deaths, assists, effort)}"""
    actors = {i: SimpleNamespace(id=i, camp=row[0], generation=0, info=dict(acct_id=100+i, tank_id=10000019, tank_level=1))
              for i, row in rows.items()}
    stats = {i: [row[2], row[1], row[1], row[3], *[0]*17] for i, row in rows.items()}
    return SimpleNamespace(actors=actors, geometry=SimpleNamespace(id=map_id), scene_id=9, state={}, pk=dict(
        stats=stats, effort={i: dict(row[4]) for i, row in rows.items()}, scores={1: 0, 2: 0},
        begin=0, end=1000, finished=True, winner=winner, **pk))


class MvpTest(unittest.TestCase):
    TEAM = {1: (1, 10, 6, 2, dict(damage=20000, taken=8000)),
            2: (1, 4, 3, 8, dict(damage=18000, heal=6000, taken=12000)),
            3: (1, 2, 5, 6, dict(damage=12000, taken=10000))}

    def test_the_agreed_example(self):
        arena = board(self.TEAM)
        self.assertEqual({i: round(v, 1) for i, v in honors.mvp_points(arena).items()}, {1: 31.6, 2: 36.2, 3: 18.2})
        won = honors.medals(arena)
        self.assertEqual((won['mvp'], won['kill'], won['best_loser']), (2, 1, None))

    def test_mvp_from_the_winners_and_title_for_the_losers(self):
        rows = {**self.TEAM, 4: (2, 20, 0, 9, dict(damage=90000)), 5: (2, 1, 4, 0, dict(damage=100))}
        for winner, mvp, loser in ((1, 2, 4), (2, 4, 2), (0, None, None)):
            with self.subTest(winner=winner):
                arena = board(rows, winner=winner)
                won = honors.medals(arena)
                self.assertEqual((won['mvp'], won['best_loser'], won['kill']), (mvp, loser, 4))
                _, packet = pk_rules.settlement(arena)
                name = len(f'local-pk-{arena.scene_id}')
                fields = struct.unpack_from('<7IH', packet, len(packet)-name-30)
                account = lambda ident: 100+ident if ident else 0
                self.assertEqual(fields[3], account(mvp))
                self.assertEqual(fields[5:7], (account(mvp), account(loser)))
                self.assertEqual([i for i in rows if compute_is_mvp(arena, arena.actors[i], winner)], [mvp] if mvp else [])

    def test_objectives_count_only_on_their_maps_and_when_somebody_did_them(self):
        quiet = {1: (1, 5, 0, 0, dict(damage=5000)), 2: (1, 4, 0, 0, dict(damage=5000, objective=3))}
        self.assertEqual(honors.medals(board(quiet, 19))['mvp'], 1)
        for map_id in (7, 9, 10, 37, 170, 70):
            self.assertEqual(honors.medals(board(quiet, map_id))['mvp'], 2)
        self.assertEqual(honors.medals(board(quiet, 12))['mvp'], 1)
        self.assertEqual(honors.medals(board(quiet, 12, structure_damage={2: 900}))['mvp'], 2)
        points = honors.mvp_points(board({1: (1, 1, 0, 0, dict(damage=1, taken=1))}, 7))
        self.assertAlmostEqual(points[1], 100)  # No objective done: back to 45 / 45 / 10.

    def test_control_healing_and_shields_are_worth_damage(self):
        arena = board({1: (1, 0, 0, 0, dict(damage=3000)), 2: (1, 0, 0, 0, dict(heal=1000, shield=1000, control_ms=6000))})
        points = honors.mvp_points(arena)
        self.assertGreater(points[2], points[1])
        self.assertEqual(honors.support_points(arena.pk, 2), 32)

    def test_support_medal_needs_no_assist(self):
        arena = board({1: (1, 0, 0, 2, {}), 2: (1, 0, 0, 0, dict(heal=2500))})
        self.assertEqual(honors.medals(arena)['assist'], 2)


class AssistTest(ArenaTest):
    tank_id = CAPTAIN

    def setUp(self):
        super().setUp()
        self.killer = self.add_actor(3, camp=1)
        self.killer.position = (self.player.position[0]+60, self.player.position[1])
        self.arena.pk = None
        pk_rules.initialize(self.arena, self.now())
        self.target.hp = self.target.max_hp = D(100000)

    def kill(self, killer=None):
        (killer or self.killer).damage(D(10**7), self.now(), target=self.target, school='true')
        self.assertFalse(self.target.alive)
        return self.arena.pk['stats'][self.player.id][3]

    def effort(self, key, ident=None):
        return self.arena.pk.get('effort', {}).get(ident or self.player.id, {}).get(key, 0)

    def active(self, slot):
        self.arena.recap_action = (self.player.id, 1, slot, 0)
        self.addCleanup(setattr, self.arena, 'recap_action', None)

    def test_damage_counts_for_seven_seconds(self):
        for wait, assists in ((7000, 1), (7001, 0)):
            with self.subTest(wait=wait):
                self.setUp()
                self.player.damage(D(50), self.now(), target=self.target)
                self.player.damage(D(50), self.now(), target=self.target)
                self.tick(wait)
                self.assertEqual(self.kill(), assists)

    def test_hit_on_a_shield(self):
        self.target.add_shield(349112, D(5000), self.now(), duration=9000)
        hp = self.target.hp
        self.player.damage(D(100), self.now(), target=self.target, school='true')
        self.assertEqual(self.target.hp, hp)
        self.assertEqual(self.effort('damage'), 100)
        self.assertEqual(self.effort('shield', self.target.id), 0)  # Its own shield is no support.
        self.assertEqual(self.kill(), 1)

    def test_summon_works_for_its_owner(self):
        summon = self.add_actor(9, camp=1, npc_template=102, owner=self.player.id)
        summon.damage(D(100), self.now(), target=self.target, school='true')
        self.assertEqual(self.effort('damage'), 100)
        self.assertEqual(self.kill(), 1)

    def test_slow_gives_an_assist_but_no_control_time(self):
        self.player._buff(SLOW, self.now(), self.target.id, duration=1000)
        self.assertEqual(self.effort('control_ms'), 0)
        self.assertEqual(self.kill(), 1)

    def test_control(self):
        self.player._buff(STUN, self.now(), self.target.id, duration=1000)
        self.assertEqual(self.effort('control_ms'), 1000)
        self.assertEqual(self.kill(), 1)
        self.assertEqual(self.effort('control_ms'), 0)  # Dead at once: nothing was controlled.

    def test_overlapping_control_counts_once(self):
        self.player._buff(STUN, self.now(), self.target.id, duration=1000)
        self.tick(600)
        self.killer._buff(STUN, self.now(), self.target.id, duration=1000)
        self.assertEqual((self.effort('control_ms'), self.effort('control_ms', 3)), (1000, 600))
        self.tick(900)
        self.player._buff(STUN, self.now(), self.target.id, duration=500)
        self.assertEqual(self.effort('control_ms'), 1400)

    def test_healing_the_killer(self):
        self.killer.hp = self.killer.max_hp-100
        self.killer.restore_hp(D(500), self.now(), self.player)
        self.assertEqual(self.effort('heal'), 100)  # Only what was missing.
        self.assertEqual(self.kill(), 1)

    def test_own_healing_and_healing_somebody_else_give_no_assist(self):
        other = self.add_actor(4, camp=1)
        pk_rules.initialize(self.arena, self.now())
        for tank in (self.player, other):
            tank.hp = tank.max_hp-100
            tank.restore_hp(D(50), self.now(), self.player)
        self.assertEqual(self.effort('heal'), 50)
        self.assertEqual(self.kill(), 0)

    def test_buff_on_the_killer_only_from_an_active_skill(self):
        for slot, assists in ((None, 0), (0, 0), (3, 0), (1, 1), (2, 1), (10, 1), (4, 1)):
            with self.subTest(slot=slot):
                self.setUp()
                if slot is not None:
                    self.active(slot)
                self.player._buff(HASTE, self.now(), self.killer.id, duration=3000)
                self.assertTrue(self.killer.has_buff(HASTE, self.now()))
                self.assertEqual(self.kill(), assists)

    def test_captain_shield_protects_an_ally(self):
        self.player.cooldowns[2] = 0
        self.assertTrue(self.cast(2, 600))
        self.tick(900)
        self.assertTrue(self.killer.shields)
        self.target.damage(D(150), self.now(), target=self.killer, school='true')
        self.assertEqual(self.effort('shield'), 150)
        self.assertEqual(self.effort('taken', self.killer.id), 150)
        self.assertEqual(self.kill(), 1)

    def test_every_way_together_is_one_assist_and_the_killer_gets_none(self):
        self.player.damage(D(50), self.now(), target=self.target)
        self.player._buff(STUN, self.now(), self.target.id, duration=500)
        self.killer.hp -= 100
        self.killer.restore_hp(D(50), self.now(), self.player)
        self.killer.damage(D(50), self.now(), target=self.target)
        self.assertEqual(self.kill(), 1)
        self.assertEqual(self.arena.pk['stats'][self.killer.id][3], 0)

    def test_points_reach_the_score_row(self):
        self.player.damage(D(50), self.now(), target=self.target)
        self.kill()
        row = self.arena.pk['stats'][self.player.id]
        self.assertEqual(row[honors.SUPPORT], 100)
        self.assertGreater(self.arena.pk['stats'][self.killer.id][honors.MVP], row[honors.MVP])

    def test_finished_match_keeps_its_numbers(self):
        self.arena.pk['finished'] = True
        honors.hurt(self.arena, self.target, self.player, D(50), self.now())
        self.assertEqual(self.effort('damage'), 0)


class ModeTest(unittest.TestCase):
    def test_elimination_rounds_keep_the_effort(self):
        arena, clock = make_arena(30)
        arena.tick(clock.advance(3100))
        arena.player.damage(D(40), clock(), target=arena.bot, school='true')
        effort = arena.pk['effort'][1]['damage']
        death_mode.reset_round(arena, clock())
        self.assertEqual(arena.pk['effort'][1]['damage'], effort)
        self.assertNotIn('harmed', arena.pk)

    def test_pushing_the_cart(self):
        arena, clock = make_arena(70)
        arena.tank_test = False
        arena.tick(clock.advance(3100))
        cart = next(a for a in arena.actors.values() if a.info.get('bomb_cart') and a.camp == 1)
        arena.player.position, arena.player.motion = cart.position_at(clock()), None
        cart.advance(clock())
        before = arena.pk.get('effort', {}).get(1, {}).get('objective', 0)
        for _ in range(2):
            cart.advance(clock.advance(1000))
            arena.player.position = cart.position_at(clock())
        self.assertEqual(arena.pk['effort'][1]['objective'], before+2000)
        arena.player.position = (cart.position[0], cart.position[1]+5000)
        cart.advance(clock.advance(1000))
        self.assertEqual(arena.pk['effort'][1]['objective'], before+2000)

    def test_taking_a_flag(self):
        from bangbang.gameplay.modes.pvp import occupy_rules
        arena, clock = make_arena(7, tank_test=False)
        arena.tick(clock.advance(3100))
        flag = next(f for f in arena.pk['flags'] if not f['locked'] and f['camp'] != 1)
        arena.player.position, arena.player.motion = tuple(flag['position']), None
        occupy_rules.tick(arena, clock())
        occupy_rules.tick(arena, clock.advance(flag['capture_ms']))
        self.assertEqual(flag['camp'], 1)
        self.assertEqual(arena.pk['effort'][1]['objective'], 1)


del ArenaTest
if __name__ == '__main__':
    unittest.main()
