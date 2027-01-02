"""Every row of the death recap names the tank and the skill the damage came from."""
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_recap import PASSIVE_SLOT, source_details
from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.headless import VirtualClock


class DeathRecapSourceTest(unittest.TestCase):
    def battle(self, tank_id):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Kẻ địch', tank_id=tank_id, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=10000019, tank_level=1, name='Nạn nhân', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()
        self.addCleanup(map_tick.stop)
        self.arena.tick(self.clock.advance(3100))
        self.player, self.victim = self.arena.player, self.arena.bot
        self.player.position = (500, 540)
        self.victim.position = (560, 540)
        self.victim.info['human'] = True
        return self.player

    def rows(self):
        return [(*entry['source'][:4], entry['source'][5]) for entry in self.victim.recap_history if entry['hp']]

    def test_a_ghost_counts_for_pumpkin_as_its_passive(self):
        tank = self.battle(10000052)
        tank._spawn_ghost((560, 540), tank._summon_stats(self.clock()), tank.generation, self.clock())
        ghost, = [a for a in self.arena.actors.values() if a.info.get('npc_template') == 20001]
        ghost.damage(0, self.clock(), target=self.victim, resolved_damage=50)
        self.assertEqual(self.rows(), [(tank.id, 'Kẻ địch', 10000052, 327101, PASSIVE_SLOT)])

    def test_the_cry_of_ox_is_its_passive_even_when_no_skill_was_cast(self):
        ox = self.battle(10000103)
        ox._cry(self.clock())
        self.assertEqual(self.rows(), [(ox.id, 'Kẻ địch', 10000103, 378101, PASSIVE_SLOT)])

    def test_casts_basic_attacks_and_reflections_keep_their_own_source(self):
        tank = self.battle(10000067)
        self.arena.recap_action = (tank.id, 342201, 1, 0)
        tank.damage(0, self.clock(), target=self.victim, resolved_damage=10)
        tank.damage(0, self.clock(), target=self.victim, resolved_damage=10, basic=True)
        self.arena.recap_action = None
        tank.damage(0, self.clock(), target=self.victim, resolved_damage=10, reflected=True)
        self.assertEqual([row[3:] for row in self.rows()], [(342201, 1), (0, 0), (0, -1)])

    def test_sources_that_are_not_tanks_get_no_skill(self):
        tank = self.battle(10000067)
        tank.info['npc_template'] = 50001
        self.assertEqual(source_details(self.victim, tank)[3:6], (0, 0, -1))
        self.assertEqual(source_details(self.victim, None)[:6], (0, '', 0, 0, 0, -1))


if __name__ == '__main__':
    unittest.main()
