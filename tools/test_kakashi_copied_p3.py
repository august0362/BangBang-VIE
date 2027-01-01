"""Part 3. Exercise real C503 copies at normal ultimate power and check their effects."""
import struct
import unittest
from unittest.mock import patch

from tools.test_kakashi_copied_ult import CopyBase, PLAYER
from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.network.combat_codecs import DROP_COPY_INPUT


class CopiedPart3(CopyBase):
    def prepare(self, tank, slot, *, fallen=False):
        self.donor = 10000000 + tank
        super().setUp()
        self.enterContext(patch('bangbang.ai.legacy_policy.team_visible', return_value=True))
        # Neutral buildings also count for damage falloff on Optimus slashes.
        for actor in list(self.arena.actors.values()):
            if actor.info.get("map_object"):
                del self.arena.actors[actor.id]
        self.player.max_hp, self.player.hp = D(10000), D(6000)
        self.player.passive_ready_at = 2**60
        self.player.combat_stat = lambda key, now: D(1000)
        self.arena.rng.random = lambda: .5
        if fallen:
            self.target.fallen = True
        if slot == 2:
            view = self.copy_ult()
        else:
            self.target.last_skill = 10
            self.player.mp = 10
            self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
            self.assertEqual(self.player.mp, 0)
            self.assertEqual(self.left(), self.player.skill_cooldown(10000, 1))
            view = executor(self.player, self.player.borrowed)
            self.uses(1)
            self.tick(320)
            self.stand(150)
            self.player.mp = 0
        self.assertEqual(view._session['slot'], 1 if slot == 10 and tank in (61, 70) else slot)
        self.assertEqual(self.slot(), view.native_slot(view._session['slot'])[0])
        self.view = view
        self.hits.clear()
        return view

    def setUp(self):
        # The tank, form and requested slot are selected inside each test.
        pass

    def fire(self):
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
        self.assertTrue(self.view._session['used'])

    def done(self):
        self.tick(22000)
        self.assertEqual(self.slot(), 330201)
        self.assertIsNone(self.player.borrowed_basic(self.now()))
        self.assertFalse(self.player.borrow_sessions)
        self.assertFalse(self.player.blocked('attack', self.now()))
        self.assertFalse(self.player.is_untargetable())

    def damage(self, raw, school='physical', count=1, basic=False):
        scale = D('.99') if self.view._session['slot'] == 2 else D(1)
        self.assertEqual(self.hits, [(D(raw)*scale, school, basic)]*count)

    def buff(self, template, *, own=False, active=True):
        actor = self.player if own else self.target
        self.assertEqual(bool(actor.has_buff(template, self.now())), active, template)

    def aim(self, message=514):
        point = (PLAYER[0], PLAYER[1]+300)
        payload = (struct.pack('<Ihh', self.arena.scene_id, *point) if message == 514 else
                   struct.pack('<Ihhhh', self.arena.scene_id, *PLAYER, *point))
        self.arena.handle_for(1, message, payload)
        self.assertEqual(self.view.channel['dest'], point)

    def basic_power(self):
        # Observe the raw value *after* the actor's own damage modifiers.
        incoming = []
        original = TankActions.damage

        def record(actor, raw, now, **kwargs):
            if actor is self.player and kwargs.get('target') is self.target and kwargs.get('basic'):
                incoming.append(raw)
            return original(actor, raw, now, **kwargs)

        with patch.object(TankActions, 'damage', record):
            self.assertTrue(self.press(PLAYER[0]+450, self.target.id, slot=0, auto=True))
            self.tick(500)
        return incoming

    def test_54_ult(self):
        self.prepare(54, 2)
        self.fire()
        self.tick(1000)
        self.assertTrue(self.target.noel_box)
        self.assertEqual(self.arena.actors[self.target.noel_box].hp, 6000)
        self.assertTrue(self.target.blocked('attack', self.now()))
        self.tick(8000)
        self.assertFalse(self.target.noel_box)
        self.done()

    def test_54_r(self):
        self.prepare(54, 10)
        self.fire()
        self.tick(750)
        self.damage(1650, 'energy')
        self.buff(329402)
        self.assertEqual(self.slot(), 330201)
        self.done()

    def test_56_ult(self):
        self.prepare(56, 2)
        self.target.stats['iArmor'] = '500'
        self.fire()
        self.damage(3600, school='true')
        self.buff(331304, own=True)
        self.assertGreater(self.target.motion[1][0], self.target.motion[0][0])
        self.done()

    def test_56_execute_threshold_25_and_true_damage(self):
        from bangbang.gameplay.tanks.borrowing.quanvu_hint import eligible_target
        self.tank_id = 10000056
        super().setUp()
        self.player.stats['iAttack'] = '1000'
        self.target.max_hp = D(10000)
        self.target.stats['iArmor'] = '500'
        self.target.hp = D(2500)
        self.target.add_shield(359201, D(5000), self.now(), duration=5000)
        self.assertFalse(eligible_target(self.player, self.target, self.now()))
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id, slot=2))
        self.assertTrue(self.target.alive)
        self.assertEqual(self.target.hp, D(2500))
        # True damage ignores 500 armor: 1000 * 3.6 * 1.25 (passive <50% HP) = 4500 -> shield 5000 - 4500 = 500.
        self.assertEqual(self.target.shields[0].remaining, D(500))

        self.player.cooldowns[2] = 0
        self.target.hp = D(2499)
        self.assertTrue(eligible_target(self.player, self.target, self.now()))
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id, slot=2))
        self.assertFalse(self.target.alive)

    def test_56_execute_does_not_grant_passive(self):
        self.prepare(56, 2)
        self.target.hp = D(1)
        self.player.cooldowns[10] = deadline = self.now()+5000
        before = self.player.hp
        self.fire()
        self.assertFalse(self.target.alive)
        self.assertLessEqual(self.left(), 1500)
        self.assertEqual(self.player.hp, before)
        self.assertEqual(self.player.cooldowns[10], deadline)

    def test_56_native_execute_still_rewards(self):
        self.tank_id = 10000056
        super().setUp()
        self.target.hp = D(1)
        self.player.hp, self.player.max_hp = D(6000), D(10000)
        self.player.cooldowns[10] = self.now()+5000
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id, slot=2))
        self.assertFalse(self.target.alive)
        self.assertEqual(self.player.hp, 7000)
        self.assertEqual(self.player.cooldowns[10], 0)

    def test_56_r(self):
        self.prepare(56, 10)
        self.fire()
        self.damage(1500)
        self.buff(331222)
        self.buff(331224, own=True)
        self.done()

    def test_57_ult(self):
        self.prepare(57, 2)
        self.target.max_hp, self.target.hp = D(20000), D(10000)
        self.fire()
        self.tick(1499)
        self.assertFalse(self.hits)
        self.assertTrue(self.target.blocked('attack', self.now()))
        self.tick(1)
        self.damage(3580)
        self.assertEqual(self.player.hp, 6000)
        self.assertFalse(self.player.blocked('attack', self.now()))
        self.assertFalse(self.target.blocked('attack', self.now()))
        self.buff(332111, active=False)
        self.done()

    def test_57_r(self):
        self.prepare(57, 10)
        self.fire()
        self.tick(1000)
        self.buff(332413, own=True)
        self.buff(332414)
        self.assertTrue(self.player.stat_loans)
        self.tick(4000)
        self.damage(1000, count=5)
        self.assertFalse(self.view.link)
        self.tick(1501)
        self.buff(332413, own=True, active=False)
        self.done()

    def test_57_ult_interrupted(self):
        self.prepare(57, 2)
        self.fire()
        self.tick(300)
        self.target._buff(330145, self.now(), self.player.id, duration=300)
        self.buff(332311, own=True, active=False)
        self.buff(332313, active=False)
        self.tick(1500)
        self.assertFalse(self.hits)
        self.done()

    def test_58_ult(self):
        self.prepare(58, 2)
        self.assertEqual((self.target.mp, self.view.mp), (150, 150))
        self.fire()
        self.tick(499)
        self.assertFalse(self.hits)
        self.assertTrue(self.player.damage_immune('energy', self.now()))
        self.tick(3000)
        self.damage(1000, 'energy', 6)
        self.buff(333112, active=False)
        self.tick(501)
        self.assertFalse(self.view.channel)
        self.done()

    def test_58_ult_steer(self):
        self.prepare(58, 2)
        self.fire()
        self.tick(60)
        self.aim()
        self.tick(4100)
        self.assertFalse(self.hits)

    def test_58_r(self):
        self.prepare(58, 10)
        self.fire()
        self.tick(499)
        self.assertFalse(self.hits)
        self.tick(1)
        self.damage(1870, 'energy')
        self.buff(333402)
        self.buff(333112, active=False)
        self.done()

    def test_59_ult(self):
        self.prepare(59, 2)
        self.fire()
        self.assertEqual(self.player.hp, 6000)
        self.assertEqual(self.player.shields[0].remaining, 3600)
        self.tick(2500)
        self.damage(880, 'energy', 5)
        self.assertEqual(self.player.hp, 10000)
        self.buff(334332)
        self.buff(334111, active=False)
        self.done()

    def test_59_r(self):
        self.prepare(59, 10)
        self.fire()
        self.damage(2140, 'energy')
        self.buff(334411)
        self.buff(334412)
        self.buff(334111, active=False)
        self.done()

    def test_60_ult(self):
        self.prepare(60, 2)
        self.fire()
        self.tick(999)
        self.assertFalse(self.hits)
        self.tick(1)
        self.damage(3980)
        self.buff(335311)
        self.buff(335315, own=True)
        self.tick(3500)
        self.assertFalse(self.view.components)
        self.done()

    def test_60_marked_basic(self):
        self.prepare(60, 2)
        self.fire()
        self.tick(1200)
        self.buff(335311)
        self.assertEqual(self.basic_power(), [D(1250)])

    def test_60_r(self):
        self.prepare(60, 10)
        self.fire()
        self.tick(599)
        self.assertTrue(self.player.blocked('attack', self.now()))
        self.tick(1)
        self.damage(1990)
        self.buff(335402)
        self.done()

    def test_61_ult(self):
        self.prepare(61, 2)
        self.fire()
        self.assertTrue(self.player.damage_immune('physical', self.now()))
        self.tick(1000)
        self.buff(336311, own=True)
        self.assertEqual(self.player.hp, 8960)
        self.assertIsNotNone(self.target.motion)
        self.done()

    def test_61_fallen_ult(self):
        self.prepare(61, 2, fallen=True)
        self.assertEqual(self.slot(), 336701)
        self.fire()
        self.damage(4550)
        self.buff(336702)
        self.done()

    def test_61_r_copies_fallen_e(self):
        self.prepare(61, 10, fallen=True)
        self.assertEqual(self.slot(), 336601)
        self.fire()
        self.tick(500)
        self.damage(1950)
        self.done()

    def test_62_ult(self):
        self.prepare(62, 2)
        self.assertEqual(self.view._session['cooldown'], 500)
        self.fire()
        self.assertEqual(self.left(), 500)
        self.assertEqual(self.hits[0][1], 'true')
        self.buff(8190312, own=True)
        self.buff(8190315, own=True)
        for stage in (1, 2):
            self.tick(500)
            self.assertEqual(self.view.ult_stage_at(self.now()), stage)
            self.hits.clear()
            self.player.mp = 0
            self.fire()
            self.damage(800)
            self.assertEqual(self.left(), 500 if stage == 1 else 1500)
        self.tick(7000)
        self.buff(8190312, own=True, active=False)
        self.done()

    def test_62_r(self):
        self.prepare(62, 10)
        self.fire()
        self.tick(500)
        self.damage(1500)
        self.buff(8190423)
        self.done()

    def test_63_ult(self):
        self.prepare(63, 2)
        self.fire()
        self.assertEqual(self.slot(0), 338311)
        self.assertEqual(self.player.hp, 8500)
        self.target.hp = D(1)
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id, slot=0, auto=True))
        self.tick(400)
        self.damage(1000, basic=True)
        self.assertFalse(self.target.alive)
        for template in (338405, 338406):
            self.buff(template, own=True)
        self.buff(338421, own=True, active=False)
        self.done()

    def test_63_r(self):
        self.prepare(63, 10)
        self.fire()
        self.buff(338105, own=True)
        self.assertTrue(self.player.motion)
        self.tick(500)
        self.assertFalse(self.view.roll)
        self.done()

    def bankai_chain(self):
        self.prepare(64, 2)
        self.fire()
        self.tick(100)
        # Each step of the chain lends a Kiem Ap; it stays until a click spends it.
        self.assertEqual((self.slot(0), self.slot()), (339121, 339305))
        self.player.mp = 0
        self.fire()
        self.tick(300)
        self.damage(1080)
        self.buff(339315)
        self.assertEqual(self.slot(), 339306)
        self.hits.clear()
        self.player.mp = 0
        self.fire()
        self.assertTrue(self.player.is_untargetable())
        self.tick(1500)
        self.damage(1125, count=4)
        self.assertFalse(self.player.is_untargetable())
        self.buff(339347, own=True)
        self.buff(339111, own=True)
        self.assertEqual(self.player.buff_stacks[339111], 2)

    def test_64_ult(self):
        self.bankai_chain()
        self.assertTrue(self.press(PLAYER[0]+450, slot=0))
        self.done()

    def test_64_weakness_after_gai(self):
        self.bankai_chain()
        now = self.now()
        interval = self.player.fire_interval(now)
        expected = self.view._donor.fire_interval(self.view, now)
        self.assertEqual((interval, self.basic_power()), (expected, [D('623.7')]))

    def test_64_native_r_still_costs_thirty(self):
        self.tank_id = 10000064
        super().setUp()
        self.player.mp = 29
        self.assertFalse(self.press(PLAYER[0]+150, self.target.id, slot=10))
        self.player.mp = 30
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id, slot=10))
        self.assertEqual(self.player.mp, 0)

    def test_64_r(self):
        self.prepare(64, 10)
        self.fire()
        self.assertEqual(self.player.mp, 0)
        self.tick(500)
        self.damage(1485)
        self.buff(339402)
        self.buff(339111, own=True)
        self.assertTrue(self.press(PLAYER[0]+450, slot=0))
        self.buff(339111, own=True, active=False)
        self.done()

    def test_65_ult(self):
        self.prepare(65, 2)
        self.fire()
        self.tick(700)
        self.damage(4440, 'energy')
        self.buff(340302)
        self.buff(340103, active=False)
        self.done()

    def test_65_r(self):
        self.prepare(65, 10)
        self.fire()
        self.tick(500)
        self.damage(2050, 'energy')
        self.assertTrue(any(s.shield_id == '340403' and s.remaining == 1500 for s in self.player.shields))
        self.buff(340103, active=False)
        self.done()

    def test_66_ult(self):
        self.prepare(66, 2)
        self.fire()
        self.assertTrue(self.player.damage_immune('physical', self.now()))
        self.tick(500)
        self.damage(2230, 'energy')
        self.hits.clear()
        for i in range(1, 13):
            self.tick(500)
            self.damage(820, 'energy', i)
            self.buff(341311)
            self.buff(341313, own=True)
            self.assertEqual(self.player.hp, 6000+300*(i//2))
        self.done()
        self.assertEqual(self.player.hp, 7800)

    def test_66_r(self):
        self.prepare(66, 10)
        self.fire()
        self.buff(341401, own=True)
        for i in range(1, 6):
            self.tick(500)
            self.assertEqual(self.player.hp, 6000+300*i)
        self.done()
        self.assertEqual(self.player.hp, 7500)

    def test_67_ult(self):
        self.prepare(67, 2)
        self.fire()
        self.tick(300)
        self.damage(2550)
        self.buff(342304)
        self.player.mp = 0
        self.fire()
        self.advance(600)
        self.assertIn((D(5100)*D('.99'), 'physical', False), self.hits)
        self.assertEqual(self.view.space_recast['stage'], 3)
        self.player.mp = 0
        self.fire()
        self.tick(100)
        self.assertFalse(self.view.space_recast)
        self.done()

    def test_67_r(self):
        self.prepare(67, 10)
        self.fire()
        self.tick(1000)
        self.damage(525, count=5)
        self.assertFalse(self.view.channel)
        self.done()

    def test_67_ult_drag_deadline(self):
        self.prepare(67, 2)
        self.fire()
        self.tick(300)
        deadline = self.view.space_recast['until']
        self.assertEqual(self.view.native_slot(2)[4], deadline)
        self.assertEqual(struct.unpack_from('<IBbQQ', self.player._cooldown(1)[1])[4], deadline)

    def test_67_hold_e_still_gives_up(self):
        self.prepare(67, 2)
        self.fire()
        self.tick(300)
        self.option(DROP_COPY_INPUT)
        self.assertIsNone(self.player.borrowed)
        self.assertIsNone(self.view.dash)

    def test_67_r_steer(self):
        self.prepare(67, 10)
        self.fire()
        self.aim(510)
        self.tick(200)
        self.aim()
        self.tick(800)
        self.assertFalse(self.hits)

    def test_69_ult(self):
        self.prepare(69, 2)
        self.fire()
        self.damage(2370, 'energy')
        self.buff(343304)
        self.assertFalse(self.view.marks)
        self.assertEqual(self.slot(), 330201)
        self.done()

    def test_69_r(self):
        self.prepare(69, 10)
        self.fire()
        self.tick(1200)
        self.damage(580, 'energy', 5)
        self.assertFalse(self.view.marks)
        self.done()

    def test_70_ult(self):
        self.prepare(70, 2)
        self.fire()
        self.damage(3580)
        self.buff(344303)
        self.assertTrue(self.target.motion)
        self.done()

    def test_70_r_copies_e(self):
        self.prepare(70, 10)
        self.assertEqual(self.slot(), 344201)
        self.fire()
        self.tick(500)
        self.assertEqual(self.slot(), 344202)
        self.fire()
        self.tick(100)
        self.assertEqual(self.slot(), 330201)
        self.done()


if __name__ == '__main__':
    unittest.main()


