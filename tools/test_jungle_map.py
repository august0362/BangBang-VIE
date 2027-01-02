"""Map 174 (ba đường lính, quái rừng, buff đỏ và xanh): kiểm tra luật trên server."""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld
from bangbang.gameplay.modes.pvp import jungle_mode as jungle
from bangbang.gameplay.modifiers.battle_levels import cooldown
from bangbang.services import bot_setup_service as setup


def match(seed=1):
    world = SimulationWorld()
    world.reset(seed=seed, config=HeadlessMatchConfig(
        map_id=174, team_size=5, rl_actors_camp1=1, rl_actors_camp2=0, max_steps=10 ** 7,
        camp1_tanks=(10000019,) * 5, camp2_tanks=(10000003,) * 5))
    return world


def run(world, seconds):
    until = world.arena.clock() + seconds * 1000
    while world.arena.clock() < until and not world.step().done:
        pass


def creeps(world, kind=None, alive=True):
    return [a for a in world.arena.actors.values() if a.info.get('creep') and a.alive == alive
            and (kind is None or a.info['creep'] == kind)]


def tanks(world, camp):
    return [a for a in world.arena.actors.values() if a.camp == camp and not a.info.get('npc_template')]


def hold(world):
    """Keep every tank still, so that a test controls the fight."""
    world.arena.bot_brains.clear()
    for a in world.arena.actors.values():
        if not a.info.get('npc_template'):
            a.info['human'] = True


class JungleMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = match()
        hold(cls.world)
        run(cls.world, 24)

    def strike(self, actor, target, amount):
        actor.damage(amount, self.world.arena.clock(), target=target, school='true', basic=False)

    def test_map_is_chosen_by_hand_only(self):
        self.assertEqual(setup.MODE_MAPS['base_jungle'], 174)
        self.assertFalse(any('base_jungle' in pool for pool in setup.RANDOM_POOLS.values()))

    def test_lanes_and_camps_are_walkable(self):
        geometry = match().arena.geometry
        for name in jungle.LANES:
            for camp in (1, 2):
                _, walked = jungle.lane(name, camp)
                for d in range(0, int(walked[-1]), 48):
                    self.assertTrue(geometry.can_walk_to(tuple(round(v) for v in jungle.lane_point(name, camp, d))), (name, camp, d))
        for x, y, _ in jungle.source()['camps']:
            self.assertTrue(geometry.can_walk_to((x, y)))

    def test_wave_walks_and_jungle_waits(self):
        lane = [a for a in creeps(self.world) if a.camp]
        self.assertEqual(len([a for a in lane if a.info['creep'] == 'melee']), 12)
        self.assertEqual(len([a for a in lane if a.info['creep'] == 'ranged']), 6)
        wild = [a for a in creeps(self.world) if a.camp == 0]
        self.assertEqual(sorted(a.info['creep'] for a in wild),
                         ['blue'] * 2 + ['red'] * 2 + ['saw'] * 4 + ['spitter'] * 4)
        for a in lane:
            self.assertGreater(jungle.lane_position(a.info['lane'], a.camp, a.position_at(self.world.arena.clock()))[0], 500)
        for a in wild:
            self.assertEqual(a.position, a.spawn)

    def test_checkpoint_keeps_the_match(self):
        other = SimulationWorld()
        other.restore_snapshot(self.world.snapshot())
        before = {a.id: (type(a), a.hp, a.camp, a.info.get('lane')) for a in self.world.arena.actors.values()}
        after = {a.id: (type(a), a.hp, a.camp, a.info.get('lane')) for a in other.arena.actors.values()}
        self.assertEqual(before, after)
        run(other, 5)

    def test_walk_packets_cover_the_run_and_join_without_waiting(self):
        world = match()
        hold(world)
        run(world, 12)
        last, joins = {}, set()
        for _ in range(400):
            world.step()
            for a in creeps(world):
                if not a.camp or a.target_id or not a.motion:
                    last.pop(a.id, None)
                    continue
                old = last.get(a.id)
                if old and old != a.motion:
                    self.assertEqual((old[1], old[3]), (a.motion[0], a.motion[2]))
                    joins.add((a.info['lane'], a.camp))
                last[a.id] = a.motion
        self.assertEqual(len(joins), 6)
        for kind in ('melee', 'saw'):
            actor = creeps(world, kind)[0]
            pos, dest = (492, 3204), (492, 3084)
            packet, = actor.walk_to(pos, dest, 1, 105, world.arena.clock())
            self.assertEqual(struct.unpack_from('<IhhhBB', packet[1], 2),
                             (actor.id, *dest, 105, 1, jungle.WALK_TO))

    def test_pursuit_does_not_pace_against_a_wall(self):
        world = SimulationWorld()
        world.restore_snapshot(self.world.snapshot())
        target = tanks(world, 2)[0]
        soldier = next(a for a in creeps(world, 'melee') if a.camp == 1)
        saw = next(a for a in creeps(world, 'saw') if a.spawn == (1164, 3012))
        for actor, pos, blocked, clear in (
            (soldier, (2899, 514), (2899, 879), (2550, 514)),
            (saw, (1164, 3012), (1529, 3012), (1030, 3335)),
        ):
            for dest in (blocked, clear):
                actor.position, actor.motion = pos, None
                target.position = dest
                now = world.arena.clock()
                path = [pos]
                for _ in range(8):
                    actor.engage(target, now)
                    if not actor.motion:
                        break
                    now = actor.motion[3]
                    path.append(actor.motion[1])
                self.assertEqual(len(path), len(set(path)), path)
                if dest == clear:
                    self.assertLessEqual(math.dist(path[-1], dest), 110)

    def test_buffs_leash_and_transfer(self):
        world = match(2)
        hold(world)
        run(world, 21)
        arena, now = world.arena, world.arena.clock()
        killer, rival = tanks(world, 1)[0], tanks(world, 2)[0]
        red, blue = creeps(world, 'red')[0], creeps(world, 'blue')[0]
        # A hit wakes the monster up; far from home it gives up and heals.
        killer.position = (red.position[0] + 150, red.position[1])
        killer.damage(200, now, target=red, school='true')
        self.assertEqual(red.angry_at, killer.id)
        hp = killer.hp
        run(world, 4)
        self.assertLess(killer.hp, hp)
        killer.position = (red.spawn[0] + 1500, red.spawn[1])
        run(world, 8)
        self.assertEqual(red.hp, red.max_hp)
        now = arena.clock()
        plain = cooldown(killer, 10000)
        exp = killer.info['battle_exp']
        for monster in (red, blue):
            killer.damage(10 ** 6, now, target=monster, school='true')
            self.assertFalse(monster.alive)
        self.assertGreater(killer.info['battle_exp'] + killer.info['battle_level'] * 1000, exp + 1000)
        self.assertTrue(killer.has_buff(jungle.RED, now) and killer.has_buff(jungle.BLUE, now))
        self.assertLessEqual(cooldown(killer, 10000), round(plain * .8))
        # Red: an ordinary hit burns and slows.
        rival.position = (2544, 2544)
        fast = rival._speed(now)
        killer.damage(50, now, target=rival, basic=True)
        self.assertLess(rival._speed(now), fast)
        hp = rival.hp
        run(world, 4)
        self.assertEqual(hp - rival.hp, 150)
        # The blessing moves to whoever destroys its owner.
        now = arena.clock()
        rival.damage(10 ** 6, now, target=killer, school='true')
        self.assertTrue(rival.has_buff(jungle.RED, now) and rival.has_buff(jungle.BLUE, now))
        # Both monsters come back, with the same id.
        run(world, 121)
        self.assertTrue(red.alive and blue.alive)

    def test_one_open_lane_opens_the_base(self):
        world = match(3)
        hold(world)
        run(world, 4)
        arena, now = world.arena, world.arena.clock()
        attacker = tanks(world, 1)[0]
        base = next(a for a in arena.actors.values() if a.info.get('base') and a.camp == 2)
        towers = [a for a in arena.actors.values() if a.info.get('map_turret') and a.camp == 2]
        self.assertEqual(len(towers), 9)
        self.assertEqual(sum(not t.turret_locked() for t in towers), 3)
        self.assertTrue(base.turret_locked())
        lane = [t for t in towers if jungle.lane_position('mid', 1, t.position)[1] < 330]
        for t in sorted(lane, key=lambda t: jungle.lane_position('mid', 1, t.position)[0]):
            self.assertFalse(t.turret_locked())
            attacker.damage(10 ** 6, now, target=t, school='true', basic=True)
            self.assertFalse(t.alive)
        self.assertFalse(base.turret_locked())
        attacker.damage(10 ** 6, now, target=base, school='true', basic=True)
        self.assertTrue(arena.pk['finished'])
        self.assertEqual(arena.pk['winner'], 1)

    def test_only_jungle_last_hit_heals(self):
        world = SimulationWorld()
        world.restore_snapshot(self.world.snapshot())
        now = world.arena.clock()
        killer, ally = tanks(world, 1)[:2]
        for kind, percent in [('melee', 0), ('ranged', 0), ('saw', 6), ('spitter', 6),
                              ('red', 10), ('blue', 10)]:
            with self.subTest(kind=kind):
                victim = next(a for a in creeps(world, kind) if a.camp != killer.camp)
                for a in (killer, ally):
                    a.position = victim.position_at(now)
                    a.hp = a.max_hp / 2
                killer.damage(10 ** 6, now, target=victim, school='true')
                self.assertFalse(victim.alive)
                # EXP can level either tank up. Compare ratios, not raw HP.
                self.assertAlmostEqual(float(killer.hp / killer.max_hp), .5 + percent / 100, places=4)
                self.assertAlmostEqual(float(ally.hp / ally.max_hp), .5, places=4)
        killer.hp = killer.max_hp - 1
        jungle.give_buffs(creeps(world, 'saw')[0], killer, now)
        self.assertEqual(killer.hp, killer.max_hp)
        killer.hp = jungle.D(0)
        self.assertFalse(jungle.give_buffs(creeps(world, 'saw')[0], killer, now))
        self.assertEqual(killer.hp, 0)

    def test_bots_fight_and_monsters_are_reused(self):
        world = match(4)
        for a in tanks(world, 1):
            a.info['human'] = False
        run(world, 200)
        self.assertLess(len(creeps(world)) + len(creeps(world, alive=False)), 70)
        self.assertTrue(all(a.info['battle_level'] > 1 for a in tanks(world, 1) + tanks(world, 2)))
        for a in tanks(world, 1) + tanks(world, 2):
            self.assertTrue(math.isfinite(a.position[0]))

    def test_jungle_kill_healing(self):
        from bangbang.engine.combat_math import D
        world = match(5)
        hold(world)
        run(world, 21)
        now = world.arena.clock()
        killer = tanks(world, 1)[0]
        # Lock level so EXP from red/blue buffs doesn't skew the HP diff.
        killer.info['battle_level'] = 20
        for kind, pct in (('saw', D('.06')), ('spitter', D('.06')), ('red', D('.10')), ('blue', D('.10'))):
            monster = creeps(world, kind)[0]
            killer.hp = killer.max_hp * D('.30')
            before = killer.hp
            killer.damage(10 ** 6, now, target=monster, school='true')
            self.assertEqual(round(killer.hp - before), round(killer.max_hp * pct), kind)
        for kind in ('melee', 'ranged', 'super'):
            minion = next((a for a in creeps(world, kind) if a.camp == 2), None)
            if minion is None:
                minion, _ = jungle.spawn(world.arena, now, dict(
                    template=jungle.TEMPLATES[kind][1], npc_template=jungle.TEMPLATES[kind][1],
                    creep=kind, lane='mid', offset=0, scale=1), 2, (2544, 2544))
            killer.hp = killer.max_hp * D('.30')
            before = killer.hp
            killer.damage(10 ** 6, now, target=minion, school='true')
            self.assertEqual(killer.hp, before, kind)

    def test_bosses_spawn_reward_aoe_and_respawn(self):
        from bangbang.engine.combat_math import D
        drops = jungle.geometry()['air_drops']
        self.assertNotIn([1716, 1524], drops)
        self.assertNotIn([3372, 3564], drops)

        world = match(6)
        hold(world)
        arena = world.arena
        # Advance to dragonet spawn (120s)
        saw_notices = []
        while arena.clock() - arena.pk['begin'] < 122000:
            res = world.step()
            for mid, body in (res.packets if hasattr(res, 'packets') else ()):
                if mid == 1501:
                    saw_notices.append(body.decode('utf-8', 'ignore'))
        dragonet = creeps(world, 'dragonet')
        self.assertEqual(len(dragonet), 1)
        d = dragonet[0]
        self.assertEqual(d.position, (3372, 3564))
        self.assertGreaterEqual(int(d.max_hp), 12000)
        self.assertEqual(creeps(world, 'boss'), [])

        # Kill dragonet: whole camp 1 team gets 150 EXP
        now = arena.clock()
        team = tanks(world, 1)
        levels_before = {a.id: (a.info.get('battle_level', 1), a.info.get('battle_exp', 0)) for a in team}
        pkts, _ = team[0].damage(10 ** 6, now, target=d, school='true')
        self.assertFalse(d.alive)
        self.assertTrue(any(mid == 1501 for mid, _ in pkts))
        for a in team:
            lv, xp = a.info.get('battle_level', 1), a.info.get('battle_exp', 0)
            self.assertGreater((lv, xp), levels_before[a.id])

        # Verify dragonet checkpoint and respawn at +180s
        snap_world = SimulationWorld()
        snap_world.restore_snapshot(world.snapshot())
        run(snap_world, 181)
        self.assertEqual(len(creeps(snap_world, 'dragonet')), 1)

        # Advance original world to Demon Boss spawn (300s)
        run(world, 182)
        bosses = creeps(world, 'boss')
        self.assertEqual(len(bosses), 1)
        b = bosses[0]
        self.assertEqual(b.position, (1716, 1524))
        self.assertGreaterEqual(int(b.max_hp), 30000)

        # Stationary boss fires ranged + AoE on every 3rd shot
        foe = tanks(world, 2)[0]
        foe.position = (1916, 1524)
        foe.hp = foe.max_hp
        b.angry_at = foe.id
        b.think_at = 0
        for _ in range(3):
            b.shoot_at = arena.clock()
            b.fire(foe, arena.clock())
        self.assertEqual(b.shot_count, 3)
        self.assertEqual(b.position, (1716, 1524))

        # Kill Demon Boss: whole team gets 300 EXP + buff 4099 (+15% damage for 90s)
        now = arena.clock()
        pkts, _ = team[0].damage(10 ** 6, now, target=b, school='true')
        self.assertFalse(b.alive)
        self.assertTrue(any(mid == 1501 for mid, _ in pkts))
        for a in team:
            self.assertTrue(a.has_buff(jungle.BOSS_BUFF, now))
        # Compare damage with and without buff 4099
        rival = tanks(world, 2)[0]
        rival.position = (2544, 2544)
        rival.hp = rival.max_hp
        team[0].damage(100, now, target=rival, school='physical', basic=False)
        dealt_buff = rival.max_hp - rival.hp
        team[0].active_buffs.pop((team[0].id, jungle.BOSS_BUFF), None)
        rival.hp = rival.max_hp
        team[0].damage(100, now, target=rival, school='physical', basic=False)
        dealt_plain = rival.max_hp - rival.hp
        self.assertGreater(dealt_buff, dealt_plain * D('1.10'))
        # Respawn after 300s
        run(world, 301)
        self.assertEqual(len(creeps(world, 'boss')), 1)

    def test_skill_upgrades_map_174_only_and_checkpoint(self):
        from bangbang.engine.combat_math import D
        from bangbang.gameplay.modifiers import battle_levels as bl
        from bangbang.services.battle_entry import self_snapshot_packets
        from bangbang.network.combat_codecs import SKILL_UPGRADE_NOTICE

        world = match(7)
        hold(world)
        run(world, 2)
        arena, now = world.arena, world.arena.clock()
        hero, rival = tanks(world, 1)[0], tanks(world, 2)[0]
        hero.info['human'] = True

        # Grant levels up to 5 (100+115+155+215 = 585): 4 points, R still locked
        bl.grant(hero, 700, now)
        self.assertEqual(hero.info['battle_level'], 5)
        self.assertEqual(hero.info['skill_points'], 4)
        self.assertFalse(bl.can_upgrade_skill(hero, 10))
        self.assertTrue(bl.can_upgrade_skill(hero, 1))

        # Measure base skill CD and damage on slot 1
        base_cd = hero.skill_cooldown(10000, slot=1)
        rival.hp = rival.max_hp
        arena.current_slot = 1
        try:
            hero.damage(200, now, target=rival, school='true', basic=False)
            dmg_r0 = rival.max_hp - rival.hp
        finally:
            arena.current_slot = None

        # Upgrade slot 1 twice (+10% damage, -6% cooldown)
        self.assertTrue(bl.upgrade_skill(hero, 1, now))
        self.assertTrue(bl.upgrade_skill(hero, 1, now))
        self.assertEqual(bl.skill_rank(hero, 1), 2)
        up_cd = hero.skill_cooldown(10000, slot=1)
        self.assertEqual(up_cd, round(base_cd * D('.94')))
        rival.hp = rival.max_hp
        arena.current_slot = 1
        try:
            hero.damage(200, now, target=rival, school='true', basic=False)
            dmg_r2 = rival.max_hp - rival.hp
        finally:
            arena.current_slot = None
        self.assertEqual(round(dmg_r2), round(dmg_r0 * D('1.10')))
        # Basic attack is NOT boosted by slot 1 rank
        rival.hp = rival.max_hp
        hero.damage(200, now, target=rival, school='true', basic=True)
        self.assertEqual(round(rival.max_hp - rival.hp), round(dmg_r0))

        # Level to 7: R unlocks, max 3 ranks
        bl.grant(hero, 2000, now)
        self.assertGreaterEqual(hero.info['battle_level'], 6)
        self.assertTrue(bl.can_upgrade_skill(hero, 10))
        for _ in range(3):
            self.assertTrue(bl.upgrade_skill(hero, 10, now))
        self.assertFalse(bl.can_upgrade_skill(hero, 10))

        # Checkpoint & reconnect snapshot preserve ranks and send 1998
        clone = SimulationWorld()
        clone.restore_snapshot(world.snapshot())
        c_hero = tanks(clone, 1)[0]
        self.assertEqual(bl.skill_rank(c_hero, 1), 2)
        self.assertEqual(bl.skill_rank(c_hero, 10), 3)
        snaps = self_snapshot_packets({'room': {'map_id': 174, 'camp': 1}, 'char_id': c_hero.info['acct_id'],
                                       'name': 't', 'tank_id': c_hero.info['tank_id'], 'tank_level': 5}, c_hero)
        self.assertTrue(any(mid == SKILL_UPGRADE_NOTICE for mid, _ in snaps))

        # Bot spends skill points automatically
        bot = tanks(world, 2)[0]
        bot.info['human'] = False
        bl.grant(bot, 1500, now)
        self.assertGreater(sum(bl.skill_ranks(bot).values()), 0)

        # Disabled on map 50
        w50 = SimulationWorld()
        w50.reset(seed=7, config=HeadlessMatchConfig(map_id=50, team_size=1, rl_actors_camp1=1, rl_actors_camp2=0, max_steps=100))
        h50 = next(a for a in w50.arena.actors.values() if not a.info.get('npc_template'))
        self.assertFalse(bl.skill_upgrade_enabled(h50))
        self.assertEqual(bl.upgrade_skill(h50, 1, w50.arena.clock()), [])


if __name__ == '__main__':
    unittest.main()
