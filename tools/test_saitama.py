"""Saitama's charged punch: fully charged and up close it one-hits thin tanks and
nearly kills thick ones; distance and a shorter charge both weaken it.

Run from the project root:
    runtime\\python\\python.exe -B -X utf8 -m unittest tools.test_saitama -v
"""
import unittest

from tools.test_kakashi_copied_p5 import D, P5Base, PLAYER
from bangbang.gameplay.tanks.registry import REGISTRY
from bangbang.engine.viewers import for_viewer
from bangbang.network.combat_codecs import scene
from bangbang.gameplay.tanks.saitama import punch_closeness, punch_hp_share

HP = 10**6  # Far beyond what 316% attack could ever remove.


class SaitamaPunchTest(P5Base):
    def battle(self, *, foe=None, copy=False, hp=HP, dist=150):
        """Player (Saitama, or Kakashi holding his ultimate) facing one enemy."""
        extra = (foe,) if foe else ()
        arena, clock, actor, enemy, slot = self.make(102, 2, copy=copy, target_hp=hp, extra_bots=extra)
        if foe:
            enemy.position, enemy.motion = (PLAYER[0], PLAYER[1] - 900), None
            enemy = arena.actors[3]
            enemy.camp = 3 - actor.camp
            enemy.max_hp = enemy.hp = D(hp)
        # Turrets and robots must not take part in the measurements.
        self.others = {i: a for i, a in arena.actors.items() if i not in arena.pk['stats']}
        arena.actors = {i: arena.actors[i] for i in arena.pk['stats']}
        for a in arena.actors.values():
            a.pk_safe_until = 0
        self.arena, self.clock, self.actor, self.enemy, self.slot = arena, clock, actor, enemy, slot
        self.spot = (PLAYER[0] + dist, PLAYER[1])
        return enemy

    def hold(self, ms):
        """Keep the enemy in front of the punch, whatever its bot wants to do."""
        for _ in range(ms // 20):
            if self.enemy.alive:
                self.enemy.position, self.enemy.motion = self.spot, None
            self.arena.tick(self.clock.advance(20))

    def charge(self):
        self.assertTrue(self.cast(self.arena, self.slot, *self.spot, target=self.enemy.id))

    def punch(self):
        self.charge()
        self.hold(3040)

    def test_charge_preserves_stealth_and_reduces_damage_until_release(self):
        for stealth in (510501, 30105, 358902):
            with self.subTest(stealth=stealth):
                self.battle()
                actor, now = self.actor, self.clock()
                def damage(school):
                    before = actor.hp
                    self.enemy.damage(D(100), self.clock(), target=actor, school=school,
                                      critical_handled=True, ignore_armor=True)
                    return before - actor.hp
                normal = {s: damage(s) for s in ('true', 'physical', 'energy')}
                actor._buff(stealth, now, duration=10000)
                self.charge()
                self.assertTrue(actor.has_buff(stealth, now))
                self.hold(500)
                for school, base in normal.items():
                    self.assertGreater(base, 0)
                    self.assertEqual(damage(school), base * D('.2'))
                self.assertTrue(actor.has_buff(stealth, self.clock()))
                self.charge()
                self.assertFalse(actor.has_buff(stealth, self.clock()))
                self.assertFalse(actor.has_buff(377325, self.clock()))

    def test_e_and_r_hit_for_boosted_attack_ratios(self):
        for slot, ratio in [(1, '2.475'), (10, '1.925')]:
            with self.subTest(slot=slot):
                self.battle()
                hits = []
                attack = self.actor.combat_stat('iAttack', self.clock())
                self.actor.damage = lambda raw, now, **kw: (hits.append(raw / attack) or [], D(0))
                self.assertTrue(self.cast(self.arena, slot, *self.spot, target=self.enemy.id))
                self.hold(600)
                self.assertEqual(hits, [D(ratio)])

    def test_invisible_charge_does_not_send_aim_to_opponents(self):
        for stealth in (None, 30105, 510501, 358902):
            with self.subTest(stealth=stealth):
                self.battle()
                self.arena.state['multiplayer_players'] = [1, 2]
                self.enemy.info['human'] = True
                actor, now = self.actor, self.clock()
                if stealth:
                    actor._buff(stealth, now, duration=10000)
                ready = scene(skills=(actor._skill_event(377301, actor.position_at(now), self.spot, ready=1),))
                packets = self.cast(self.arena, self.slot, *self.spot, target=self.enemy.id)
                self.assertIn(ready, for_viewer(packets, actor))
                self.assertEqual(ready in for_viewer(packets, self.enemy), not stealth)

    def test_charge_neither_grants_nor_extends_external_stealth(self):
        for stealth in (None, 30105, 510501, 358902):
            with self.subTest(stealth=stealth):
                self.battle()
                if stealth:
                    self.actor._buff(stealth, self.clock(), duration=800)
                self.charge()
                self.assertEqual(26 in self.actor.buff_types(self.clock()), bool(stealth))
                self.hold(1000)
                self.assertTrue(self.actor.has_buff(377325, self.clock()))
                self.assertNotIn(26, self.actor.buff_types(self.clock()))

    def test_auto_release_breaks_stealth(self):
        self.battle()
        self.actor._buff(30105, self.clock(), duration=10000)
        self.charge()
        self.hold(2980)
        self.assertTrue(self.actor.has_buff(30105, self.clock()))
        self.hold(40)
        self.assertFalse(self.actor.has_buff(30105, self.clock()))

    def test_full_charge_kills_through_hp_armor_and_shield(self):
        enemy = self.battle()
        enemy.stats = dict(enemy.stats, iArmor='5000')
        enemy.add_shield(304111, D(HP), self.clock(), duration=60000)
        self.assertTrue(enemy.shields)
        self.punch()
        self.assertFalse(enemy.alive)

    def test_thick_tank_loses_three_quarters_and_its_shield(self):
        enemy = self.battle(foe=10000034)  # Hulk.
        enemy.stats = dict(enemy.stats, iArmor='5000')
        enemy.add_shield(304111, D(HP), self.clock(), duration=60000)
        self.charge()
        while self.actor.ready:
            self.hold(20)
        self.assertTrue(enemy.alive)
        self.assertFalse(enemy.shields)
        self.assertAlmostEqual(float(enemy.hp / enemy.max_hp), .25, places=2)

    def test_wounded_thick_tank_dies(self):
        enemy = self.battle(foe=10000034)
        self.charge()
        self.hold(2900)
        enemy.hp = enemy.max_hp * D('.7')  # Set late: Hulk heals himself meanwhile.
        self.hold(140)
        self.assertFalse(enemy.alive)

    def test_thin_and_thick_follow_the_tank_classes(self):
        from bangbang.persistence.template_repo import table_rows_merged
        base = {int(r['nTankId']): r for r in table_rows_merged('TankBaseTemplate_table.xml')}
        fighter = ('战士', '肉盾', 'Chiến sĩ')
        for tank in REGISTRY.selectable_tank_ids():
            thick = any(word in base[tank]['szDescription'] for word in fighter)
            share = punch_hp_share(type('T', (), {'info': {'tank_id': tank}}))
            self.assertEqual(share, D('.75') if thick else 1, base[tank]['szName'])

    def test_kill_is_credited_to_saitama(self):
        self.battle()
        before = self.arena.pk['stats'][self.actor.id][1]
        self.punch()
        self.assertEqual(self.arena.pk['stats'][self.actor.id][1], before + 1)

    def lost(self, charge_ms, dist=150, foe=10000085, shield=0):
        """Share of max HP one punch takes, without the wall hit that may follow."""
        enemy = self.battle(foe=foe, dist=dist)
        enemy.damage = lambda *a, **k: ([], False)
        if shield:
            enemy.add_shield(304111, enemy.max_hp * D(shield), self.clock(), duration=60000)
        self.charge()
        if charge_ms < 3000:
            self.hold(charge_ms)
            enemy.hp = enemy.max_hp
            self.assertTrue(self.cast(self.arena, self.slot, *self.spot, target=enemy.id))
        else:
            while self.actor.ready:
                self.hold(20)
        return float(1 - enemy.hp / enemy.max_hp)

    def test_farther_is_weaker(self):
        # Only a full charge within 240 kills.
        shares = [self.lost(3000, dist) for dist in (150, 230, 300, 400, 500, 590)]
        self.assertEqual(shares[:2], [1, 1])
        self.assertEqual(shares, sorted(shares, reverse=True))
        self.assertAlmostEqual(shares[2], .9, delta=.02)
        self.assertAlmostEqual(shares[-1], .417, delta=.02)

    def test_shorter_charge_is_weaker(self):
        shares = [self.lost(ms) for ms in (3000, 2900, 2500, 2000, 1500, 1000)]
        self.assertEqual(shares[0], 1)
        self.assertLess(shares[1], .95)
        self.assertEqual(shares, sorted(shares, reverse=True))
        self.assertAlmostEqual(shares[3], .45, delta=.03)

    def test_quick_tap_stays_an_ordinary_hit(self):
        enemy = self.battle()  # A million HP: only attack-based damage plus a sliver of max HP.
        self.charge()
        self.hold(100)
        self.assertTrue(self.cast(self.arena, self.slot, *self.spot, target=enemy.id))
        self.assertLess(float(1 - enemy.hp / enemy.max_hp), .003)

    def test_shield_absorbs_a_weaker_punch(self):
        self.assertAlmostEqual(self.lost(3000, 400), .733, delta=.02)
        self.assertAlmostEqual(self.lost(3000, 400, shield='.3'), .433, delta=.02)
        self.assertEqual(self.lost(3000, 150, shield='.3'), 1)

    def test_closeness_curve(self):
        self.assertEqual([punch_closeness(d) for d in (0, 240, 420, 600, 700)], [1, 1, D('.7'), D('.4'), D('.4')])

    def test_elsa_hit_cap_does_not_stop_it(self):
        enemy = self.battle(foe=10000106)
        self.punch()
        self.assertFalse(enemy.alive)

    def test_damage_immunity_still_protects(self):
        enemy = self.battle()
        enemy.info['damage_immune'] = True
        self.punch()
        self.assertEqual(enemy.hp, enemy.max_hp)

    def test_kirito_rescue_still_works_once(self):
        enemy = self.battle(foe=10000096)
        enemy.passive_ready_at = 0
        self.punch()
        self.assertTrue(enemy.alive)
        self.assertGreater(enemy.passive_ready_at, self.clock())

    def test_structures_and_monsters_take_ordinary_damage(self):
        enemy = self.battle()
        enemy.info['npc_template'] = 1
        self.punch()
        self.assertTrue(enemy.alive)
        self.assertLess(enemy.max_hp - enemy.hp, D(5000))

    def test_every_structure_on_the_map_is_marked_as_one(self):
        self.battle()
        self.assertTrue(self.others)
        for a in self.others.values():
            self.assertTrue(a.info.get('npc_template'), a)

    def test_target_outside_the_cone_survives(self):
        enemy = self.battle()
        self.charge()
        self.spot = (PLAYER[0] - 150, PLAYER[1])  # Behind him: the aim is locked at the cast.
        self.hold(3040)
        self.assertEqual(enemy.hp, enemy.max_hp)

    def test_kakashi_copy_follows_the_same_rule(self):
        enemy = self.battle(copy=True)
        self.punch()
        self.assertFalse(enemy.alive)


if __name__ == '__main__':
    unittest.main()
