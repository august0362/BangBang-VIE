"""Songoku Rework part 2: staged evolution bonuses, Saiyan Rage HP/regen, staged E, Ki Burst shield, 16s Space.

Run from the project root:  python tools/test_songoku_rework.py
"""
import random
import struct
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks import songoku, songoku_data as data

PLAYER = (500, 540)
FAR = (1500, 1500)


class SongokuBase(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        bots = [dict(object_id=2 + i, acct_id=1234 + i, tank_id=10000019, tank_level=1,
                     name=f'Opponent{i}', side='enemies') for i in range(4)]
        state = dict(char_id=555, name='Tester', tank_id=data.TANK_ID, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=bots)
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player = self.arena.player
        self.assertIsInstance(self.player, songoku.SongokuActions)
        self.enemies = [a for a in self.arena.actors.values() if a.camp != self.player.camp]
        self.assertGreaterEqual(len(self.enemies), 4)
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()
        self.addCleanup(map_tick.stop)
        self.player.position, self.player.motion = PLAYER, None
        self.place(0)

    def now(self):
        return self.clock()

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def place(self, count, distance=100):
        for index, enemy in enumerate(self.enemies):
            enemy.motion = None
            enemy.position = (PLAYER[0] + distance, PLAYER[1] + 10 * index) if index < count else FAR

    def set_stage(self, stage):
        self.player.info['songoku_stage'] = stage

    def base_max(self):
        return self.player.max_hp / self.player.rage_hp_multiplier


class StageParameterTests(unittest.TestCase):
    def test_table_values(self):
        self.assertEqual(data.EVOLUTION_SECONDS, (0, 15, 35, 60, 90))
        self.assertEqual(tuple(f[0] for f in data.FORMS), data.EVOLUTION_SECONDS)
        self.assertEqual(data.PASSIVE_RADII, (336, 360, 384, 408, 432))
        self.assertEqual(data.MOVE_SPEED_BONUS, tuple(D(x) for x in ('0', '.05', '.1', '.15', '.2')))
        self.assertEqual(data.ARMOR_BONUS, tuple(D(x) for x in ('0', '.1', '.2', '.3', '.4')))
        self.assertEqual(data.OUT_OF_COMBAT_REGEN, tuple(D(x) for x in ('.005', '.0075', '.01', '.0125', '.015')))
        self.assertEqual(tuple(f[6] for f in data.FORMS), tuple(D(x) for x in ('.9', '.92', '.94', '.96', '1')))
        self.assertEqual(data.TELEPORT_RANGES, (336, 360, 384, 408, 432))
        self.assertEqual(data.TELEPORT_DAMAGE, tuple(D(x) for x in ('1.2', '1.4', '1.6', '1.8', '2')))
        self.assertEqual(data.TELEPORT_WINDUPS, (600, 500, 400, 300, 200))
        self.assertEqual(tuple(f[4] for f in data.FORMS), tuple(D(x) for x in ('2.1', '2.35', '2.65', '3', '4.2')))
        self.assertEqual((data.BEAM_COOLDOWN, data.TELEPORT_COOLDOWN, data.KI_BURST_COOLDOWN), (16000, 6000, 5000))

    def test_client_metadata(self):
        kit = data.kit_payload()
        self.assertEqual([s['teleportRange'] for s in kit['stages']], list(data.TELEPORT_RANGES))
        self.assertEqual([s['teleportWindupMs'] for s in kit['stages']], list(data.TELEPORT_WINDUPS))
        self.assertEqual([s['passiveRadius'] for s in kit['stages']], list(data.PASSIVE_RADII))
        self.assertEqual(kit['beamCooldownMs'], 16000)
        row = data.studio_skill_row(data.TELEPORT, {}, 2)
        self.assertEqual((row['iRange'], row['iSingTime']), (384, 400))
        self.assertEqual(data.studio_skill_row(data.BEAM, {}, 0)['iCoolTime'], 16000)


class PassiveTests(SongokuBase):
    def test_max_hp_per_enemy_tank_preserves_ratio_and_caps(self):
        base = self.player.max_hp
        self.player.hp = base / 2
        self.player.last_combat_at = self.now()  # In combat: isolate the HP swap from regen.
        self.place(2)
        self.player._aura(self.now())
        self.assertEqual(self.player.max_hp, base * D('1.10'))
        self.assertAlmostEqual(float(self.player.hp / self.player.max_hp), .5, places=4)
        self.assertTrue(self.player.has_buff(316132, self.now()))
        self.place(4)
        self.player._aura(self.now())
        self.assertEqual(self.player.max_hp, base * D('1.15'))
        self.assertTrue(self.player.has_buff(316133, self.now()))
        self.assertAlmostEqual(float(self.player.hp / self.player.max_hp), .5, places=4)
        self.place(0)
        self.player._aura(self.now())
        self.assertEqual(self.player.max_hp, base)
        self.assertAlmostEqual(float(self.player.hp / self.player.max_hp), .5, places=4)

    def test_radius_by_stage_and_npc_excluded(self):
        self.place(1, distance=350)
        self.assertEqual(self.player._count(self.now()), 0)
        self.set_stage(1)
        self.assertEqual(self.player._count(self.now()), 1)
        self.enemies[0].info['npc_template'] = 1
        self.assertEqual(self.player._count(self.now()), 0)

    def test_out_of_combat_regen_and_interruption(self):
        now = self.now()
        self.player.hp = self.player.max_hp / 2
        self.player.last_combat_at = now - 4999
        self.assertEqual(self.player._regenerate(now), [])
        self.player.last_combat_at = now - 5000
        with patch.object(self.player, 'restore_hp', wraps=self.player.restore_hp) as heal:
            self.player._regenerate(now)
        heal.assert_called_once_with(self.player.max_hp * D('.005'), now)
        self.set_stage(4)
        before = self.player.hp
        self.player.last_combat_at = None
        self.player._regenerate(now + 1000)
        self.assertAlmostEqual(self.player.hp - before, self.player.max_hp * D('.015'), delta=D('.001'))
        # Taking hostile damage re-enters combat immediately.
        self.enemies[0].damage(D(50), self.now(), target=self.player, school='energy')
        self.assertTrue(self.player.in_combat(self.now()))
        self.assertEqual(self.player._regenerate(self.now()), [])
        # Dealing damage also counts as combat.
        self.player.last_combat_at = None
        self.player.damage(D(50), self.now(), target=self.enemies[0], school='energy')
        self.assertTrue(self.player.in_combat(self.now()))

    def test_regen_respects_wound(self):
        self.player.last_combat_at = None
        self.player.hp = self.player.max_hp / 2
        before = self.player.hp
        with patch.object(self.player, 'dark_poison_stacks', return_value=5):
            self.player._regenerate(self.now())
        self.assertAlmostEqual(self.player.hp - before, self.player.max_hp * D('.005') * D('.5'), delta=D('.001'))


class EvolutionBonusTests(SongokuBase):
    def test_armor_speed_and_persistence_after_death(self):
        now = self.now()
        armor, eg_armor, speed = (self.player.combat_stat('iArmor', now), self.player.combat_stat('iEgArmor', now),
                                  self.player._speed(now))
        base_speed = int(self.player.stats['iSpeed'])
        self.set_stage(3)
        self.player.evolution_presentation(now, refresh=True)
        self.assertEqual(self.player.combat_stat('iArmor', now), armor * D('1.3'))
        self.assertEqual(self.player.combat_stat('iEgArmor', now), eg_armor * D('1.3'))
        self.assertEqual(self.player._speed(now), speed + round(base_speed * D('.15')))
        self.place(3)
        self.player._aura(now)
        self.player.commit_hp(D(0), self.now())
        self.assertFalse(self.player.alive)
        self.assertEqual(self.player.rage_hp_multiplier, 1)
        self.player._respawn(self.now(), self.player.generation)
        now = self.now()
        self.assertTrue(self.player.alive)
        self.assertEqual(self.player.stage, 3)
        self.assertEqual(self.player.hp, self.player.max_hp)
        self.assertEqual(self.player.combat_stat('iArmor', now), armor * D('1.3'))
        self.set_stage(4)  # Bonuses do not stack across forms: only the current form applies.
        self.assertEqual(self.player.combat_stat('iArmor', now), armor * D('1.4'))


class SkillTests(SongokuBase):
    def capture_damage(self):
        calls, original = [], self.player.damage
        def damage(raw, now, **kwargs):
            calls.append(raw)
            return original(raw, now, **kwargs)
        self.player.damage = damage
        return calls

    def test_basic_ratio(self):
        self.set_stage(2)
        with patch.object(self.player, 'shoot', return_value=[]) as shoot:
            self.player.cast(0, PLAYER, (700, 540), 0, self.now())
        self.assertEqual(shoot.call_args.args[4], self.player.combat_stat('iEgAtk', self.now()) * D('.94'))

    def test_teleport_stage_range_damage_windup(self):
        target = self.enemies[0]
        self.place(1, distance=370)
        self.assertIsNone(self.player._teleport_target(target.id, PLAYER, self.now()))
        self.set_stage(2)
        self.assertIs(self.player._teleport_target(target.id, PLAYER, self.now()), target)
        calls = self.capture_damage()
        power = self.player.combat_stat('iEgAtk', self.now())
        self.assertTrue(self.player.cast(1, PLAYER, target.position, target.id, self.now()))
        self.assertEqual(self.player.cooldowns[1], self.now() + 6000)
        self.tick(399)
        self.assertEqual(calls, [])
        self.tick(1)
        self.assertEqual(calls, [power * D('1.6')])
        self.assertTrue(target.has_buff(316213, self.now()))

    def test_ground_teleport_clamped_to_stage_range(self):
        landing = self.player._teleport_landing(PLAYER, (PLAYER[0] + 1000, PLAYER[1]), self.now())
        self.assertLessEqual(abs(landing[0] - PLAYER[0]), 337)

    def burst(self):
        self.player.burst_cooldown_until = 0
        self.player.evolution_requirement_met = lambda now: False
        return self.player.cast(10, PLAYER, PLAYER, 0, self.now())

    def shield(self):
        return sum((s.remaining for s in self.player.shields
                    if s.shield_id == str(data.KI_BURST_SHIELD) and s.expires_ms > self.now()), D(0))

    def test_ki_burst_shield_amount_replace_and_expiry(self):
        self.place(4)
        self.player._aura(self.now())
        self.assertTrue(self.burst())
        self.assertAlmostEqual(self.shield(), self.player.max_hp * D('.18'), delta=D('.01'))
        self.assertEqual(self.player.burst_cooldown_until, self.now() + 5000)
        self.place(1)
        self.assertTrue(self.burst())
        self.assertAlmostEqual(self.shield(), self.player.max_hp * D('.06'), delta=D('.01'))
        self.tick(2501)
        self.assertEqual(self.shield(), 0)

    def test_ki_burst_no_shield_without_enemy_or_on_evolution(self):
        self.place(0)
        self.assertTrue(self.burst())
        self.assertEqual(self.shield(), 0)
        self.place(2)
        self.player.evolution_cooldown_until = 0
        self.player.evolution_requirement_met = lambda now: True
        self.assertTrue(self.player.cast(10, PLAYER, PLAYER, 0, self.now()))
        self.assertEqual(self.player.stage, 1)
        self.assertEqual(self.shield(), 0)

    def test_ki_burst_empower_window(self):
        self.place(0)
        self.player._aura(self.now())
        base_hp = self.player.max_hp
        eatk = self.player.combat_stat('iEgAtk', self.now())
        interval = self.player.fire_interval(self.now())
        self.assertTrue(self.burst())
        now = self.now()
        self.assertTrue(self.player.empowered(now))
        self.assertEqual(self.player.max_hp, base_hp * D('1.08'))
        self.assertEqual(self.player.combat_stat('iEgAtk', now), eatk / (1 + self.player.attr_bonus((5,), now) - D('.1'))
                         * (1 + self.player.attr_bonus((5,), now)))
        self.assertLess(self.player.fire_interval(now), interval)
        self.assertEqual(self.player.incoming_cc_duration({}, 30, 316213, 1000, now), 750)
        self.tick(data.KI_EMPOWER_MS + 1)
        now = self.now()
        self.assertFalse(self.player.empowered(now))
        self.assertEqual(self.player.max_hp, base_hp)
        self.assertEqual(self.player.fire_interval(now), interval)
        self.assertEqual(self.player.incoming_cc_duration({}, 30, 316213, 1000, now), 1000)

    def test_ki_burst_empower_recast_extends_and_death_clears(self):
        self.place(0)
        self.assertTrue(self.burst())
        self.tick(2000)
        self.assertTrue(self.burst())
        self.tick(1500)  # First window's end event must not cut the refreshed window.
        self.assertTrue(self.player.empowered(self.now()))
        self.player.on_death()
        self.assertEqual(self.player.empower_until, 0)
        self.assertFalse(self.player.empowered(self.now()))

    def test_skill_text_markup_is_balanced(self):
        for name, description in data.SKILL_TEXT.values():
            self.assertEqual(description.count('#COLOR_'), description.count('_END#'), name)

    def test_space_damage_and_cooldown(self):
        self.set_stage(4)
        now = self.now()
        self.player.cast(2, PLAYER, (700, 540), 0, now)
        self.assertEqual(self.player.cooldowns[2], now + 16000)
        self.tick(data.FORMS[4][7])
        beam = self.player.active_beam
        self.assertIsNotNone(beam)
        ticks = data.FORMS[4][8] // data.BEAM_TICK_MS
        self.assertEqual(beam['raw'] * ticks, self.player.combat_stat('iEgAtk', self.now()) * D('4.2'))


if __name__ == '__main__':
    unittest.main()
