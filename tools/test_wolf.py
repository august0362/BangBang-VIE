"""Low-HP defenses and the moving five-second Whirl boost."""
import unittest
from tools.test_kakashi_copied_p5 import D, P5Base, PLAYER
from bangbang.gameplay.tanks.wolf import WHIRL_BOOST


class WolfTest(P5Base):
    def battle(self, dist=250):
        arena, clock, wolf, enemy, _ = self.make(40, 2, copy=False, dist=dist)
        arena.actors = {1: wolf, 2: enemy}
        wolf.hp = D(5000)
        wolf.stats = dict(wolf.stats, iArmor='0', iEgArmor='0')
        wolf.passive_ready_at = 0
        return arena, clock, wolf, enemy

    def test_claw_width_hits_on_both_edges_but_not_beyond(self):
        for slot, radius in [(1,72), (0,54)]:
            for offset in (-radius-1, -radius, radius, radius+1):
                with self.subTest(slot=slot,offset=offset):
                    arena,clock,w,enemy = self.battle(150)
                    enemy.position = (PLAYER[0]+150,PLAYER[1]+offset)
                    self.assertTrue(self.cast(arena,slot,PLAYER[0]+360,target=0))
                    self.step(arena,clock,600)
                    self.assertEqual(enemy.hp < enemy.max_hp, abs(offset) <= radius)
                    if slot == 1:
                        self.assertEqual(enemy.has_buff(314212,clock()), abs(offset) <= radius)
                        if abs(offset)>radius:
                            self.assertEqual(w.position_at(clock()), (PLAYER[0]+360,PLAYER[1]))

    def test_dash_keeps_forward_depth_and_ignores_targets_behind(self):
        for distance in (150, -50, 397):
            with self.subTest(distance=distance):
                arena,clock,w,enemy = self.battle(distance)
                self.assertTrue(self.cast(arena,1,PLAYER[0]+360,target=0))
                self.step(arena,clock,600)
                self.assertEqual(enemy.hp < enemy.max_hp,distance==150)
                self.assertEqual(w.position_at(clock())[0],PLAYER[0]+(114 if distance==150 else 360))

    def test_wolf_fighter_base_hp(self):
        from bangbang.ai.elite.teamwork import role_for
        from bangbang.persistence.template_repo import tank_stats
        _, _, w, _ = self.battle()
        self.assertEqual(role_for(w), 'fighter')
        self.assertEqual([int(tank_stats(10000040, level)['iHp']) for level in range(1, 7)],
                         [3536, 3677, 3890, 4173, 4526, 4950])

    def test_missing_hp_scaling(self):
        _, clock, w, enemy = self.battle()
        for hp, chance, reduction in [(10000,'.25','0'), (5000,'.375','.35'), (1000,'.475','.63'), (1,'.499975','.69993'), (0,'.50','.70')]:
            w.hp = D(hp)
            self.assertEqual(w.counter_chance(), D(chance))
            self.assertEqual(w.modify_incoming_damage(enemy, 100, 'true', False, clock()), (D(reduction),))

    def test_damage_reduced_once_and_counter_uses_hp_after_hit(self):
        for school, basic in [('physical',True), ('physical',False), ('energy',False), ('true',False)]:
            with self.subTest(school=school, basic=basic):
                arena, clock, w, enemy = self.battle()
                arena.rng.random = lambda: .39
                enemy.damage(D(1000), clock(), target=w, school=school, basic=basic, critical_handled=True)
                self.assertEqual(w.hp, D(4350))
                self.assertTrue(w.has_buff(314121,clock()))

    def test_counter_rolls_each_hit_until_success_then_waits_500ms(self):
        arena, clock, w, enemy = self.battle()
        now = clock()
        w.cooldowns[2] = now + 5000
        rolls = iter([.50, .50, .10, .10])
        arena.rng.random = lambda: next(rolls)

        def hit(**kwargs):
            enemy.damage(D(10), clock(), target=w, critical_handled=True, **kwargs)

        hit(basic=True)
        hit(school='energy')
        self.assertEqual(w.counter_ready_at, 0)
        hit(periodic=True)
        self.assertEqual(w.counter_ready_at, now + 500)
        hit(basic=True)
        self.step(arena, clock, 499)
        hit(school='true')
        self.assertEqual(w.cooldowns[2], now + 4850)
        self.assertEqual(w.counter_ready_at, now + 500)
        self.step(arena, clock, 1)
        hit(basic=True)
        self.assertEqual(w.counter_ready_at, now + 1000)
        self.step(arena, clock, 60)
        self.assertEqual(w.cooldowns[2], now + 4700)
        self.assertEqual(w.r_count, 2)

    def test_counter_ignores_reflection_zero_loss_and_fatal_hits(self):
        arena, clock, w, enemy = self.battle()
        arena.rng.random = lambda: 0
        for raw, reflected in [(100, True), (0, False), (100000, False)]:
            enemy.damage(D(raw), clock(), target=w, school='true', reflected=reflected)
            self.assertEqual(w.counter_ready_at, 0)
        self.assertFalse(w.alive)

    def test_whirl_refund_once_per_cast_clamped_to_ready(self):
        arena, clock, w, enemy = self.battle(400)
        now = clock()
        w.cooldowns[2] = now + 1000
        packets = self.cast(arena, 10, PLAYER[0])
        self.assertEqual(enemy.hp, enemy.max_hp)
        self.assertEqual(w.cooldowns[2], now + 850)
        self.assertIn(w._cooldown(2), packets)
        self.cast(arena, 10, PLAYER[0])  # R is locked for four seconds.
        self.assertEqual(w.cooldowns[2], now + 850)
        w._r(now + 800)
        self.assertEqual(w.cooldowns[2], now + 800)
        self.assertNotIn(w._cooldown(2), w._r(now + 801))

    def test_whirl_multiple_hits_do_not_stack_refund(self):
        arena, clock, w, enemy, _ = self.make(40, 2, copy=False, extra_bots=(10000019,))
        other = arena.actors[3]
        other.position, other.motion = enemy.position, None
        before = enemy.hp, other.hp
        w.cooldowns[2] = clock() + 1000
        w._r(clock())
        self.assertLess(enemy.hp, before[0])
        self.assertLess(other.hp, before[1])
        self.assertEqual(w.cooldowns[2], clock() + 850)

    def test_lifesteal_on_tanks_turrets_and_bases(self):
        for kind in (None, 'base', 'map_turret'):
            for basic, hp, rate in [(True, 5000, '.25'), (False, 5000, '.475'), (False, 1000, '.655'), (False, 1, '.699955')]:
                with self.subTest(kind=kind, basic=basic, hp=hp):
                    arena, clock, w, enemy = self.battle(140)
                    enemy.hp = enemy.max_hp = D(10000)
                    enemy.fire_turret = lambda now: []
                    w.hp = D(hp)
                    if kind:
                        enemy.info[kind] = True
                    before = enemy.hp
                    if basic:
                        self.cast(arena, 0, PLAYER[0]+300)
                        self.step(arena, clock, 500)
                    else:
                        w._hit(enemy, D(1000), clock(), own_ratio='.05')
                    loss = before - enemy.hp
                    self.assertGreater(loss, 0)
                    # Each damage component rounds its heal to one thousandth.
                    self.assertAlmostEqual(w.hp - hp, loss * D(rate) / (2 if kind else 1), delta=D('.002'))

    def test_no_healing_from_props_or_hidden_hp_even_with_crystals(self):
        from unittest.mock import patch
        for flags in [dict(map_object=True), dict(map_object=True, npc_template=1),
                      dict(npc_template=4260042), dict(npc_template=102)]:
            for basic in [False, True]:
                with self.subTest(flags=flags,basic=basic):
                    _, clock, w, enemy = self.battle()
                    enemy.info.update(flags)
                    hp, before = w.hp, enemy.hp
                    with patch('bangbang.gameplay.modifiers.crystal_combat.vamp', return_value=D('.05')):
                        w._hit(enemy, D(200), clock(), basic=basic, own_ratio=0 if basic else '.05')
                    self.assertLess(enemy.hp, before)
                    self.assertEqual(w.hp, hp)

    def test_health_bar_units_and_structures_can_still_heal(self):
        _, _, w, enemy = self.battle()
        for template in (20003, 373201, 368402):
            enemy.info['npc_template'] = template
            self.assertEqual(w.lifesteal_rate(enemy, D('.4')), D('.4'))
        enemy.info.update(map_object=True, map_turret=True)
        self.assertEqual(w.lifesteal_rate(enemy, D('.4')), D('.2'))

    def test_structure_penalty_includes_crystals_and_only_affects_wolf(self):
        from unittest.mock import patch
        _, clock, w, enemy = self.battle()
        enemy.info['base'] = True
        self.assertEqual(enemy.lifesteal_rate(enemy, D('.3')), D('.3'))
        before = enemy.hp
        with patch('bangbang.gameplay.modifiers.crystal_combat.vamp', return_value=D('.05')):
            w.damage(1000, clock(), target=enemy, basic=True, lifesteal=D('.25'))
        self.assertGreater(before, enemy.hp)
        self.assertAlmostEqual(w.hp - 5000, (before - enemy.hp) * D('.15'), delta=D('.001'))

    def test_copied_whirl_does_not_refund_kakashi_ult(self):
        arena, clock, k, _, slot = self.make(40, 10, copy=True)
        ready = k.cooldowns[2] = clock() + 2000
        self.assertTrue(self.cast(arena, slot, PLAYER[0]+150))
        self.assertEqual(k.cooldowns[2], ready)

    def test_taunt_and_boost_have_independent_timers(self):
        arena,clock,w,enemy = self.battle(185)
        start = clock()
        self.assertTrue(self.cast(arena,2,PLAYER[0]))
        self.assertTrue(enemy.has_buff(314303,start+2999))
        self.assertFalse(enemy.has_buff(314303,start+3000))
        self.assertEqual(w.whirl_radius(start+4999),324)
        self.assertEqual(w.whirl_radius(start+5000),185)

    def test_boost_follows_caster_and_does_not_expand_taunt(self):
        arena,clock,w,enemy = self.battle(250)
        self.assertTrue(self.cast(arena,2,PLAYER[0]))
        self.assertFalse(enemy.has_buff(314303,clock()))
        self.assertEqual(enemy.hp, enemy.max_hp)
        w.position = (PLAYER[0]+300,PLAYER[1])
        for elapsed,dist,hit in [(10,325,False),(4999,324,True),(5000,186,False),(5001,185,True)]:
            enemy.position = (w.position[0]+dist,w.position[1])
            before = enemy.hp
            w._r(clock()+elapsed)
            self.assertEqual(enemy.hp<before,hit,(elapsed,dist))

    def test_free_counter_and_manual_r_share_the_boost(self):
        arena,clock,w,enemy = self.battle()
        self.assertTrue(self.cast(arena,2,PLAYER[0]))
        ult_ready = w.cooldowns[2]
        self.assertTrue(self.cast(arena,10,PLAYER[0]))
        self.assertEqual(w.cooldowns[2], ult_ready-150)
        self.assertLess(enemy.hp, enemy.max_hp)
        before,cd = enemy.hp,w.cooldowns[10]
        w.hp = D(1000)
        arena.rng.random = lambda: .46
        enemy.damage(D(10), clock(), target=w, basic=True, critical_handled=True)
        self.assertEqual(w.counter_ready_at, clock()+500)
        self.step(arena,clock,60)
        self.assertEqual(w.cooldowns[2], ult_ready-300)
        self.assertLess(enemy.hp,before)
        self.assertEqual((w.r_count,w.cooldowns[10]),(1,cd))
        self.step(arena,clock,4940)
        self.assertFalse(w.has_buff(WHIRL_BOOST,clock()))
        self.assertEqual(w.whirl_radius(clock()),185)

    def test_kakashi_taunt_does_not_grant_wolf_passives(self):
        arena,clock,k,enemy,slot = self.make(40,2,copy=True,dist=150)
        self.assertTrue(self.cast(arena,slot,PLAYER[0]+150))
        self.assertFalse(k.has_buff(WHIRL_BOOST,clock()))
        self.assertFalse(k.has_buff(314101,clock()))


if __name__ == '__main__':
    unittest.main()
