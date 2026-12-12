import random
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.geometry import BattleMap
from bangbang.engine.headless import VirtualClock
from bangbang.engine.map_overlays import MAP_12_SPAWNS
from bangbang.gameplay.modes.entertainment.clone_mode import apply_room_clone
from bangbang.gameplay.modes.pvp.pk_rules import finish, score_packets
from bangbang.network.combat_codecs import scene, stop_move
from bangbang.network.multiplayer_gate import MultiplayerGate
from bangbang.services import bot_setup_service as bots
from bangbang.services.room_service import RoomHub


def make_arena(map_id=19, *, bot_attacks=False):
    clock = VirtualClock()
    state = dict(char_id=555, name='Tester', tank_id=10000019, tank_level=1,
                 room=dict(map_id=map_id, camp=1, mode=3, room_type=2, tank_test=True),
                 battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                     tank_id=10000019, tank_level=1, name='Opponent', side='enemies')])
    return BattleArena(state, clock=clock, rng=random.Random(42), bot_attacks=bot_attacks), clock


class MatchRulesTest(unittest.TestCase):
    def make_gate(self):
        state = dict(char_id=555, tank_id=10000019)
        gate = MultiplayerGate(None, state, None, None, None, hub=RoomHub())
        gate._refresh_profile = lambda: None
        return gate

    def test_public_rooms_have_no_bots_even_with_saved_preferences(self):
        from unittest.mock import patch

        gate = self.make_gate()
        saved = dict(bots.default_setup(), allies=[5, 5], enemies=[6, 5, 4])
        with patch.object(bots, 'load_setup', return_value=saved):
            for request in ({'team_size': 3}, {'team_size': 3, 'entertainment_mode': 'happy'}):
                with self.subTest(request=request):
                    _, roster = gate._create_from_request(request)
                    self.assertEqual(roster, [])

    def test_explicit_add_uses_level_one_and_can_roll_base_or_skin(self):
        gate = self.make_gate()
        gate._room = lambda: {'config': {}}
        bot = gate._add_bot({'camp': 2, 'level': 6})
        self.assertEqual((bot['camp'], bot['level'], bot['tank_level']), (2, 1, 1))
        from bangbang.ai import cosmetics
        looks = set()
        for seed in range(100):
            tank = {'tank_id': 10000019}
            cosmetics.roll(tank, random.Random(seed))
            looks.add(tank['tank_ext'])
        self.assertIn(0, looks)
        self.assertGreater(len(looks), 1)

    def test_rank_waits_for_second_player_without_bot_fallback(self):
        clock = VirtualClock()
        hub = RoomHub(clock=clock)
        first = hub.register(1010, {'name': 'First'})
        hub.open_rank_party(1010, first, team_size=1)
        hub.enqueue_rank(1010, first)
        clock.advance(120)
        self.assertEqual(hub.claim_rank_groups(), [])
        second = hub.register(1011, {'name': 'Second'})
        hub.open_rank_party(1011, second, team_size=1)
        hub.enqueue_rank(1011, second)
        groups = hub.claim_rank_groups()
        self.assertEqual([g['account_ids'] for g in groups], [[1010, 1011]])

    def test_clone_keeps_a_bot_skin_if_tank_did_not_change(self):
        bot = dict(kind='bot', camp=2, public=dict(tank_id=10000019, external_id=104),
                   private=dict(tank_id=10000019, tank_ext=104))
        apply_room_clone(dict(room_id=100202, config={}, seats=[bot]))
        self.assertEqual((bot['public']['external_id'], bot['private']['tank_ext']), (104, 104))

    def move(self, arena, direction, client_pos):
        x, y = client_pos
        message = struct.pack('<HHBI', x & 0xffff, y & 0xffff, direction, arena.scene_id)
        return arena.handle_for(1, 501, message)

    def test_invalid_client_origin_resynchronizes_from_server(self):
        arena, clock = make_arena()
        arena.tick(clock.advance(3100))
        actor = arena.player
        safe = actor.spawn
        self.assertTrue(arena.geometry.can_walk_to(actor.position))
        packets = self.move(arena, 8, (-1, safe[1]))
        self.assertTrue(packets)
        self.assertEqual(actor.position, safe)

    def test_stranded_actor_with_valid_client_origin_is_recovered(self):
        arena, clock = make_arena()
        arena.tick(clock.advance(3100))
        safe = arena.player.spawn
        arena.player.position = (-24, 700)
        packets = self.move(arena, 3, safe)
        self.assertTrue(packets)
        self.assertTrue(arena.geometry.can_walk_to(arena.player.position))
        self.assertNotEqual(arena.player.position, (safe[0] + 24, safe[1]))

    def test_isolated_walkable_cell_recovers_after_blocked_input(self):
        arena, clock = make_arena(70)
        clock.advance(3100)
        cell = (252, 180)
        arena.player.position = cell
        self.move(arena, 8, cell)
        self.assertNotEqual(arena.player.position, cell)
        self.assertTrue(arena.geometry.can_walk_to(arena.player.position))

    def test_bomb_cart_returns_on_first_impact_and_explodes_on_second(self):
        arena, clock = make_arena(70)
        arena.tick(clock.advance(3100))
        cart = next(actor for actor in arena.actors.values() if actor.info.get('bomb_cart') and actor.camp == 1)

        def reach_goal():
            cart.route_index = len(cart.route) - 1
            cart.motion = (cart.route[-2], cart.route[-1], clock(), clock() + 50)
            return arena.tick(clock.advance(50))

        hp = cart.hp
        removal = scene(removed=(struct.pack('<I', cart.id),))
        first = reach_goal()
        self.assertIn((1710, struct.pack('<II', 1, 0)), first)
        self.assertIn((1997, struct.pack('<IBB', arena.scene_id, 1, 1)), first)
        self.assertIn(stop_move(arena.scene_id, cart.id, cart.spawn), first)
        self.assertNotIn(removal, first)
        self.assertFalse(arena.pk['finished'])
        self.assertEqual(cart.hp, hp)
        self.assertEqual(cart.position, cart.spawn)
        self.assertEqual(cart.route_index, 1)
        self.assertIsNone(cart.motion)
        self.assertNotIn(1708, (mid for mid, _ in first))

        arena.tick(clock.advance(50))
        self.assertEqual(arena.pk['scores'], {1: 1, 2: 0})
        second = reach_goal()
        self.assertIn((1710, struct.pack('<II', 2, 0)), second)
        self.assertIn((1997, struct.pack('<IBB', arena.scene_id, 1, 2)), second)
        self.assertIn(removal, second)
        self.assertLess(second.index(stop_move(arena.scene_id, cart.id, cart.route[-1])), second.index(removal))
        self.assertIn(1708, (mid for mid, _ in second))
        self.assertFalse(cart.alive)
        self.assertEqual(arena.pk['winner'], 1)
        self.assertFalse(arena.pk.get('escort_cart_kills'))

    def finish_escort_at_deadline(self, arena, clock):
        arena.tank_test = False
        arena.pk['end'] = clock() + 1
        packets = arena.tick(clock.advance(1))
        self.assertIn(1708, (mid for mid, _ in packets))
        return arena.pk['winner']

    def test_escort_timeout_prefers_enemy_carts_destroyed_to_tank_kills_or_progress(self):
        arena, clock = make_arena(70)
        arena.tick(clock.advance(3100))
        carts = {actor.camp: actor for actor in arena.actors.values() if actor.info.get('bomb_cart')}
        arena.player.damage(0, clock(), target=carts[2], resolved_damage=carts[2].hp)
        self.assertFalse(carts[2].alive)
        # Reprocessing a dead cart must not increase the count.
        arena.player.damage(0, clock(), target=carts[2], resolved_damage=carts[2].max_hp)
        self.assertEqual(arena.pk['escort_cart_kills'].get(1), 1)
        arena.pk['stats'][arena.bot.id][1] = 10
        arena.pk['scores'][2] = 1
        self.assertIn((1710, struct.pack('<II', 0, 1)), score_packets(arena))
        self.assertEqual(self.finish_escort_at_deadline(arena, clock), 1)

    def test_escort_timeout_uses_team_tank_kills_after_cart_tie_and_draws_on_equal_kills(self):
        for kills, winner in ((3, 2), (2, 0)):
            with self.subTest(kills=kills):
                arena, clock = make_arena(70)
                arena.tick(clock.advance(3100))
                carts = {actor.camp: actor for actor in arena.actors.values() if actor.info.get('bomb_cart')}
                arena.player.damage(0, clock(), target=carts[2], resolved_damage=carts[2].hp)
                arena.bot.damage(0, clock(), target=carts[1], resolved_damage=carts[1].hp)
                arena.pk['stats'][arena.player.id][1] = 2
                arena.pk['stats'][arena.bot.id][1] = kills
                arena.pk['scores'][1] = 1
                self.assertEqual(self.finish_escort_at_deadline(arena, clock), winner)

    def test_escort_objective_finish_still_uses_impacts_before_deadline(self):
        arena, clock = make_arena(70)
        carts = {actor.camp: actor for actor in arena.actors.values() if actor.info.get('bomb_cart')}
        arena.pk['scores'][2] = 1
        cart = carts[1]
        cart.route_index = len(cart.route) - 1
        cart.position = cart.route[-2]
        self.assertIn((1710, struct.pack('<II', 0, 1)), score_packets(arena))
        finish(arena, clock())
        self.assertEqual(arena.pk['winner'], 2)

    def test_map_twelve_uses_the_reviewed_initial_spawns(self):
        geometry = BattleMap(12)
        for camp, points in MAP_12_SPAWNS.items():
            self.assertEqual([geometry.spawn(int(camp), i) for i in range(len(points))], list(points))

    def test_maya_bots_tick_with_current_map_quests(self):
        arena, clock = make_arena(1, bot_attacks=True)
        self.assertNotIn('maya_quest', arena.pk)
        for _ in range(175):
            arena.tick(clock.advance(20))
        self.assertIn(arena.bot.id, arena.bot_brains)


if __name__ == '__main__':
    unittest.main()
