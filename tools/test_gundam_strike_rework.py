"""Unit tests for Gundam (10000019) AD physical rework and Strike/Apocalypse (10000072) global rework."""
import json
import math
from pathlib import Path
import random
import struct
import unittest

from tools.test_kakashi_copied_p5 import BattleArena, PLAYER, VirtualClock, _bot
from bangbang.engine.combat_math import D
from bangbang.persistence import roster_policy
from bangbang.persistence.template_repo import table_row, tank_stats
from bangbang.gameplay.tanks.gundam import MARK_TRUE_ATK_MULT, PHYSICAL_LIFESTEAL, range_damage_multiplier
from bangbang.gameplay.tanks.apocalypse import (
    E_PUSH_DIST,
    R_RANGE,
    R_REVEAL_BUFF,
    ULT_EXPLOSION_RADIUS,
    ULT_SPEED,
    ULT_ZONE_DURATION_MS,
    ULT_ZONE_TICK_MS,
    ULT_ZONE_TICK_MULT,
    map_edge_run,
    ult_damage_mult,
    ult_stun_ms,
)
from bangbang.gameplay.tanks.registry import REGISTRY

ROOT = Path(__file__).resolve().parents[1]


class _Base(unittest.TestCase):
    def run_ticks(self, arena, clock, ms):
        for _ in range(ms // 20):
            arena.tick(clock.advance(20))

    def make_arena(self, tank_id, enemy_id=10000031, *, level=1, extra_enemies=(), enemy_pos=None):
        clock = VirtualClock()
        bots = [_bot(enemy_id, 2)] + [_bot(eid, 2) for eid in extra_enemies]
        room = dict(map_id=19, camp=1, mode=3, room_type=0 if extra_enemies else 2, tank_test=not extra_enemies)
        arena = BattleArena(dict(
            char_id=555, name='T', tank_id=tank_id, tank_level=level,
            room=room,
            battle=dict(scene_id=601), bots=bots), clock=clock, rng=random.Random(7))
        arena.tick(clock.advance(3100))
        p = arena.player
        p.position, p.motion = PLAYER, None
        # Disable allied/enemy map turrets during isolated math tests
        for actor in arena.actors.values():
            if actor.info.get('map_object') or actor.info.get('robo'):
                actor.hp = D(0)
        t = arena.actors[2]
        t.motion = None
        t.max_hp = t.hp = D(10**6)
        if enemy_pos is not None:
            t.position = enemy_pos
        return arena, clock, p, t


class GundamReworkTest(_Base):
    def test_templates_and_registry(self):
        defn = REGISTRY.get(10000019)
        self.assertEqual(defn.school, 'physical')
        self.assertEqual(defn.role, 'artillery')
        base = table_row('TankBaseTemplate_table.xml', nTankId=10000019)
        self.assertEqual(base['nType'], '1')
        stats = tank_stats(10000019, 1)
        self.assertEqual(stats['iAttack'], '268')
        self.assertEqual(stats['iEgAtk'], '107')
        self.assertEqual(stats['iCentesis'], '32')
        self.assertEqual(stats['iEgCtsis'], '18')
        self.assertEqual(stats['nFireRange'], '620')
        self.assertEqual(table_row('SkillTemplate_table.xml', nId=302701)['iRange'], '680')
        self.assertEqual(table_row('SkillTemplate_table.xml', nId=302801)['iRange'], '700')
        self.assertEqual(table_row('SkillTemplate_table.xml', nId=302901)['iCoolTime'], '10000')
        self.assertEqual(table_row('EffectTemplate_table.xml', nId=302902)['nEffectValB'], '240')
        self.assertEqual(table_row('BuffTemplate_table.xml', nBuffId=302601)['iPersistTime'], '2500')
        self.assertEqual(table_row('BuffTemplate_table.xml', nBuffId=302602)['iPersistTime'], '2500')
        for eid, power in {302600: '1.40', 302611: '1.35', 302701: '0.82', 302801: '4.10', 302911: '1.12'}.items():
            eff = table_row('EffectTemplate_table.xml', nId=eid)
            self.assertEqual(D(eff['fAddVal']), D(power))
            self.assertEqual(eff['iHarmType'], '1')
            self.assertEqual(eff['iAddType'], '1')

    def test_range_damage_curve(self):
        self.assertEqual(range_damage_multiplier(100), D('0.85'))
        self.assertEqual(range_damage_multiplier(219), D('0.85'))
        self.assertEqual(range_damage_multiplier(220), D('1'))
        self.assertEqual(range_damage_multiplier(360), D('1'))
        self.assertAlmostEqual(float(range_damage_multiplier(490)), 1.10, places=4)
        self.assertEqual(range_damage_multiplier(620), D('1.20'))
        self.assertEqual(range_damage_multiplier(700), D('1.20'))

    def test_physical_school_and_armor_mitigation(self):
        arena, clock, p, t = self.make_arena(10000019, enemy_pos=(PLAYER[0] + 300, PLAYER[1]))
        t.stats = dict(t.stats, iArmor='500', iEgArmor='0')
        hp_phys = t.hp
        p.cast(0, p.position, t.position, 0, clock())
        self.run_ticks(arena, clock, 600)
        loss_high_phys_armor = hp_phys - t.hp
        self.assertGreater(loss_high_phys_armor, 0)

        t.stats = dict(t.stats, iArmor='0', iEgArmor='500')
        t.position = (PLAYER[0] + 300, PLAYER[1])
        p.position, p.motion = PLAYER, None
        hp_eng = t.hp
        p.cooldowns[0] = 0
        p.cast(0, p.position, t.position, 0, clock())
        self.run_ticks(arena, clock, 600)
        loss_high_eng_armor = hp_eng - t.hp
        self.assertGreater(loss_high_eng_armor, loss_high_phys_armor * D('2'))

    def test_lifesteal_on_basic_e_r_and_not_space(self):
        self.assertEqual(PHYSICAL_LIFESTEAL, D('0.05'))
        # Basic attack heals 5% of hp loss
        arena, clock, p, t = self.make_arena(10000019, enemy_pos=(PLAYER[0] + 300, PLAYER[1]))
        p.arena.rng = random.Random(1)
        p.hp = p.max_hp - D(1000)
        hp0, t0 = p.hp, t.hp
        p.cast(0, p.position, t.position, 0, clock())
        self.run_ticks(arena, clock, 800)
        loss = t0 - t.hp
        healed = p.hp - hp0
        self.assertGreater(loss, 0)
        self.assertAlmostEqual(float(healed), float(loss * D('0.05')), delta=2.0)

        # Space laser hits at 680px and does NOT lifesteal
        arena, clock, p, t = self.make_arena(10000019, enemy_pos=(PLAYER[0] + 680, PLAYER[1]))
        p.hp = p.max_hp - D(1000)
        hp0, t0 = p.hp, t.hp
        self.assertTrue(p.cast(2, p.position, t.position, 0, clock()))
        self.run_ticks(arena, clock, 700)
        self.assertGreater(t0 - t.hp, 0, 'Space laser must reach 680px')
        self.assertEqual(p.hp, hp0, 'Space laser must NOT trigger passive lifesteal')

        # E missiles heal 5% (only physical portion; 3-hit true damage proc has no lifesteal) and reach 660px
        arena, clock, p, t = self.make_arena(10000019, enemy_pos=(PLAYER[0] + 660, PLAYER[1]))
        p.arena.rng = random.Random(3)
        p.hp = p.max_hp - D(1000)
        hp0, t0 = p.hp, t.hp
        self.assertTrue(p.cast(1, p.position, t.position, t.id, clock()))
        self.run_ticks(arena, clock, 2800)
        loss = t0 - t.hp
        self.assertGreater(loss, 0)
        healed = p.hp - hp0
        self.assertGreater(healed, 0)
        self.assertLessEqual(healed, loss * D('0.05') + D(3))
        self.assertGreater(healed, loss * D('0.03'))

    def test_three_hit_mark_deals_true_damage_and_crystal_recommendations(self):
        # Verify crystal recommendations switched to physical + basic lifesteal
        for lv, expected_ls in ((3, '5630208'), (4, '5640208'), (5, '5650208')):
            rmd = table_row('CrystalTankRmdTemplate_table.xml', nTankId=10000019, nCrystalLevel=lv)['szRmdCrystal'].split('|')
            self.assertEqual(rmd[0], f'56{lv}0101')
            self.assertIn(expected_ls, rmd)
        for lv in (1, 2):
            rmd = table_row('CrystalTankRmdTemplate_table.xml', nTankId=10000019, nCrystalLevel=lv)['szRmdCrystal'].split('|')
            self.assertEqual(rmd[0], f'56{lv}0101')

        # Verify 3rd hit adds MARK_TRUE_ATK_MULT * iAttack true damage ignoring massive armor
        arena, clock, p, t = self.make_arena(10000019, enemy_pos=(900, 1200))
        p.position = (600, 1200)
        t.stats = dict(t.stats, iArmor='5000', iEgArmor='5000')
        p.hp = p.max_hp - D(1000)
        atk = p.combat_stat('iAttack', clock())
        expected_true = atk * MARK_TRUE_ATK_MULT
        # Disable random 25% extra missile across all 3 shots so mark detonates cleanly on shot #3
        p.arena.rng = type('NoProc', (), {'random': lambda self: 0.99})()
        # First 2 hits (no proc)
        for i in range(2):
            p.cooldowns[0] = 0
            t0 = t.hp
            p.cast(0, p.position, t.position, 0, clock())
            self.run_ticks(arena, clock, 400)
            single_loss = t0 - t.hp
        # 3rd hit triggers mark detonation (135% physical + 30% true)
        p.cooldowns[0] = 0
        t0 = t.hp
        p.cast(0, p.position, t.position, 0, clock())
        self.run_ticks(arena, clock, 400)
        third_loss = t0 - t.hp
        # Against 5000 armor, physical hits are tiny (<20), while true damage alone is ~80
        self.assertGreaterEqual(third_loss - single_loss * (1 + D('1.35') / D('1.40')), expected_true - D(2))

    def test_r_recoil_240_and_10s_cooldown_and_distance_scaling(self):
        # Distance scaling on basic: <220 vs 300 vs 620
        losses = {}
        for dist in (160, 300, 620):
            arena, clock, p, t = self.make_arena(10000019, enemy_pos=(PLAYER[0] + dist, PLAYER[1]))
            t0 = t.hp
            p.damage(D(1000), clock(), target=t, school='physical', basic=True, no_proc=True)
            losses[dist] = t0 - t.hp
        self.assertAlmostEqual(float(losses[160] / losses[300]), 0.85, places=3)
        self.assertAlmostEqual(float(losses[620] / losses[300]), 1.20, places=3)

        # R recoil 240 and cooldown 10000ms (open lane y=1200)
        arena, clock, p, t = self.make_arena(10000019, enemy_pos=(1300, 1200))
        p.position = (900, 1200)
        start_x = p.position[0]
        now = clock()
        self.assertTrue(p.cast(10, p.position, t.position, 0, now))
        self.assertEqual(p.cooldowns[10], now + 10000)
        self.run_ticks(arena, clock, 600)
        self.assertAlmostEqual(start_x - p.position_at(clock())[0], 240, delta=2)


class StrikeReworkTest(_Base):
    def test_unretired_and_starter_kit(self):
        self.assertFalse(roster_policy.is_retired_tank(10000072))
        self.assertTrue(REGISTRY.is_supported(10000072))
        self.assertEqual(REGISTRY.get(10000072).role, 'artillery')
        starter = json.loads((ROOT / 'config' / 'vie_starter.json').read_text(encoding='utf-8'))
        self.assertIn(10000072, starter['starter_tank_ids'])

    def test_ult_helpers(self):
        self.assertEqual(map_edge_run((100, 500), (200, 500), 2400, 2400), 2300)
        self.assertEqual(map_edge_run((2390, 500), (2400, 500), 2400, 2400), 840)
        self.assertEqual(ult_damage_mult(0), D('2.00'))
        self.assertEqual(ult_damage_mult(1800), D('6.90'))
        self.assertEqual(ult_damage_mult(2600), D('6.90'))
        self.assertEqual(ult_stun_ms(0), 400)
        self.assertEqual(ult_stun_ms(1800), 1000)
        self.assertEqual(ult_stun_ms(2600), 1000)

    def test_ult_flies_to_map_edge_expands_hitbox_and_explosion(self):
        # Verify missile wire packet reaches map edge at ULT_SPEED when no enemy in path
        arena, clock, p, t = self.make_arena(10000072, enemy_pos=(PLAYER[0], PLAYER[1] - 500))
        start = (500, 1200)
        p.position = start
        self.assertTrue(p.cast(2, start, (start[0] + 100, start[1]), 0, clock()))
        fired = None
        for _ in range(10):
            packets = arena.tick(clock.advance(20))
            for _, data in packets:
                if len(data) >= 24:
                    # Find fire packet matching 346301 template ID
                    raw_id = struct.pack('<I', 346301)
                    idx = data.find(raw_id)
                    if idx >= 18:
                        _ident, _owner, sx, sy, ex, ey, spd, tpl = struct.unpack_from('<IIhhhhhI', data, idx - 18)
                        if tpl == 346301:
                            fired = (sx, sy, ex, ey, spd, tpl)
            if fired:
                break
        self.assertIsNotNone(fired, 'Must emit fire packet for Strike ulti 346301')
        self.assertEqual(fired[2], arena.geometry.width, 'Missile must travel to right map edge')
        self.assertEqual(fired[4], ULT_SPEED, 'Missile speed must match ULT_SPEED')

        # Off-center hit (lateral offset 50px <= 36 + 28 = 64) + splash radius 170 hits secondary
        from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld
        w = SimulationWorld()
        w.reset(HeadlessMatchConfig(
            map_id=19, team_size=2, camp1_tanks=(10000072, 10000031),
            camp2_tanks=(10000031, 10000031), disable_map_buffs=True, bot_attacks=False,
        ), seed=7)
        actors = [w.arena.actors[i] for i in w.rl_actor_ids]
        w.arena.actors = {a.id: a for a in actors}
        p, ally, t, t2 = actors
        for a in actors:
            a.pk_safe_until = 0
            a.motion = None
            a.max_hp = a.hp = D(10**6)
        p.position = (600, 1200)
        ally.position = (200, 1800)
        t.position = (1000, 1250)   # lateral offset 50px <= 36 + 28 = 64 (impact near x=960, y=1200)
        t2.position = (1000, 1350)  # dist ~155 <= explosion radius 170
        t0, t2_0 = t.hp, t2.hp
        self.assertTrue(p.cast(2, p.position, (1100, 1200), 0, w.arena.clock()))
        stunned = False
        for _ in range(40):
            w.arena.tick(w.arena.clock.advance(20) if hasattr(w.arena.clock, 'advance') else (w.arena.event_now + 20))
            if t.has_buff(346303, w.arena.clock()):
                stunned = True
        self.assertTrue(stunned)
        self.assertGreater(t0 - t.hp, 0, 'Expanded hitbox must catch lateral offset 50px')
        self.assertGreater(t2_0 - t2.hp, 0, f'Explosion radius {ULT_EXPLOSION_RADIUS} must hit nearby enemy')

    def test_ult_distance_damage_and_stun_scaling(self):
        losses = {}
        stun_durs = {}
        for dist in (200, 1400):
            arena, clock, p, t = self.make_arena(10000072, enemy_pos=(500 + dist, 1200))
            p.position = (500, 1200)
            t0 = t.hp
            self.assertTrue(p.cast(2, p.position, t.position, 0, clock()))
            first_stun = None
            for _ in range(80):
                self.run_ticks(arena, clock, 20)
                item = t.active_buffs.get((t.id, 346303))
                if item and first_stun is None:
                    first_stun = item[1] - clock()
            losses[dist] = t0 - t.hp
            stun_durs[dist] = first_stun or 0
        self.assertGreater(losses[1400], losses[200] * D('1.8'))
        self.assertGreater(stun_durs[1400], stun_durs[200] + 300)

    def test_e_knocks_back_slows_and_grants_haste(self):
        arena, clock, p, t = self.make_arena(10000072, enemy_pos=(1000, 1200))
        p.position = (800, 1200)
        start_tx = t.position[0]
        t0 = t.hp
        self.assertTrue(p.cast(1, p.position, (1100, 1200), 0, clock()))
        self.run_ticks(arena, clock, 600)
        self.assertGreater(t0 - t.hp, 0)
        self.assertGreater(t.position_at(clock())[0] - start_tx, E_PUSH_DIST - 60)
        self.assertTrue(t.has_buff(346201, clock()))
        self.assertTrue(p.has_buff(346204, clock()))

    def test_r_no_knockback_reaches_720_and_reveals_stealth(self):
        arena, clock, p, t = self.make_arena(10000072, enemy_id=10000048, enemy_pos=(PLAYER[0] + 680, PLAYER[1]))
        start_tx = t.position[0]
        t0 = t.hp
        self.assertTrue(p.cast(10, p.position, t.position, 0, clock()))
        self.run_ticks(arena, clock, 800)
        self.assertGreater(t0 - t.hp, 0, f'R pellets must reach {R_RANGE}px')
        self.assertEqual(t.position_at(clock())[0], start_tx, 'R must not knock back')
        self.assertTrue(t.has_buff(346201, clock()), 'R must slow target')
        self.assertLessEqual(t.active_buffs[(t.id, 346201)][1] - clock(), 1600)
        self.assertTrue(t.has_buff(R_REVEAL_BUFF, clock()), 'R must apply reveal buff 346402')
        self.assertIn(32, t.buff_types(clock()), 'Reveal buff must expose stealth via effect type 32')

    def test_ult_leaves_8s_continuous_damage_zone(self):
        from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld
        w = SimulationWorld()
        w.reset(HeadlessMatchConfig(
            map_id=19, team_size=2, camp1_tanks=(10000072, 10000031),
            camp2_tanks=(10000031, 10000031), disable_map_buffs=True, bot_attacks=False,
        ), seed=11)
        actors = [w.arena.actors[i] for i in w.rl_actor_ids]
        w.arena.actors = {a.id: a for a in actors}
        p, ally, inside_e, outside_e = actors
        for a in actors:
            a.pk_safe_until = 0
            a.motion = None
            a.max_hp = a.hp = D(10**6)
        p.position = (500, 1200)
        ally.position = (200, 1800)
        inside_e.position = (1000, 1200)
        outside_e.position = (1000, 1450)  # dist 250 > 170
        self.assertTrue(p.cast(2, p.position, inside_e.position, 0, w.arena.clock()))
        # Advance until impact + initial explosion settles (~1000ms)
        tick_fn = lambda ms: w.arena.tick(w.arena.clock.advance(ms) if hasattr(w.arena.clock, 'advance') else (w.arena.event_now + ms))
        for _ in range(30):
            tick_fn(20)
        self.assertTrue(w.arena.objects, 'Ulti zone object 346302 must remain active')
        in_after_blast = inside_e.hp
        out_after_blast = outside_e.hp
        self.assertEqual(out_after_blast, D(10**6), 'Enemy at 250px must be outside explosion and zone')
        # Count ticks over next 8.5s (16 ticks expected inside 8000ms)
        tick_hits = 0
        prev_hp = inside_e.hp
        for _ in range(440):
            tick_fn(20)
            if inside_e.hp < prev_hp:
                tick_hits += 1
                prev_hp = inside_e.hp
        self.assertEqual(outside_e.hp, D(10**6), 'Enemy outside radius 170 must take 0 zone damage')
        self.assertGreaterEqual(tick_hits, 15, f'Expected ~16 zone ticks over {ULT_ZONE_DURATION_MS}ms (every {ULT_ZONE_TICK_MS}ms), got {tick_hits}')
        self.assertLessEqual(tick_hits, 16)
        self.assertFalse(w.arena.objects, 'Ulti zone object must expire after 8s')
        # Verify no more damage after expiry
        after_expire_hp = inside_e.hp
        for _ in range(50):
            tick_fn(20)
        self.assertEqual(inside_e.hp, after_expire_hp, 'Zone must stop dealing damage after 8s')


if __name__ == '__main__':
    unittest.main()
