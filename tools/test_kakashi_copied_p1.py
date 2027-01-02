"""Compare actual slot 2 and R casts to Kakashi's E in identical arenas (part 1)."""
import random
import struct
import unittest
from unittest.mock import patch

from tools import test_kakashi_copied_ult as shared
from tools.test_kakashi_borrowed_e import PLAYER, bot
from bangbang.engine.battle_runtime import BattleArena, TankActions
from bangbang.engine.combat_math import D
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.gameplay.tanks.borrowing.borrowed_e_rules import NO_R
from bangbang.persistence import battle_persistence
from bangbang.persistence.template_repo import table_row


TANKS = (1, 2, 3, 8, 19, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38)
# Native-only effects. A copied cast still fails if it produces one of them.
PASSIVE = {
    8: {303111, 303121, 303122},
    19: {302601, 302602, 302612},
    30: {305100, 305101, 305102},
    31: {323102, 323103, 323104, 323121, 323122},
    33: {307121, 307122, 307131, 307132, 307133},
    35: {309111, 309131},
    36: {310111, 310112, 310151},
}


class ParityTest(shared.CopyBase):
    def setUp(self):
        # The Gundam dummy's range passive has its own test and is never copied.
        self.enterContext(patch('bangbang.gameplay.tanks.gundam.range_damage_multiplier', return_value=D(1)))
        self.enterContext(patch('bangbang.ai.legacy_policy.team_visible', return_value=True))
        self.enterContext(patch('bangbang.gameplay.maps.map_objects.tick', return_value=[]))
        self.enterContext(patch.object(TankActions, 'combat_stat', lambda self, key, now: D(1000)))

    def arena_for(self, tank, slot, copied):
        donor = 10000000 + tank
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=10000055 if copied else donor, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589),
                     bots=[bot(10000019), dict(bot(10000019), object_id=3, acct_id=1235, side='allies'),
                           dict(bot(donor), object_id=4, acct_id=1236)])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(4))
        self.tick(3100)
        self.arena.rng.random = lambda: .5
        self.player, self.target = p, target = self.arena.player, self.arena.actors[2]
        self.stand(150)
        ally, source = self.arena.actors[3], self.arena.actors[4]
        ally.position, ally.motion = (PLAYER[0]+80, PLAYER[1]), None
        source.position, source.motion = (PLAYER[0], PLAYER[1]+200), None
        p.stats = dict(p.stats, iSpeed='150', iFireInterv='900', iHp='10000')
        p.passive_ready_at = 2**60
        p.mp = 200 if copied else 150
        p.cooldowns[1 if copied else slot] = 0
        if copied:
            source.last_skill = 10
            with patch.object(source, 'is_untargetable', return_value=False):
                if slot == 2:
                    self.assertTrue(self.channel(source))
                    self.tick(1500)
                else:
                    self.assertTrue(self.press(target=source.id))
            self.assertEqual(p.mp, 200 if slot == 2 else 190)
            view = executor(p, p.borrowed)
            self.assertEqual(view._session['slot'], 1 if tank == 32 and slot == 10 else slot)
            cd = int(table_row('SkillTemplate_table.xml', nId=self.slot())['iCoolTime']) if slot == 2 else 10000
            self.assertEqual(self.left(), p.skill_cooldown(cd, 1))
        elif slot == 2:
            self.tick(1500)
        if copied: self.uses(1)
        self.tick(320)
        source.position, source.motion = (PLAYER[0]+900, PLAYER[1]), None
        self.stand(150)
        p.hp, p.max_hp = D(5000), D(10000)
        target.hp, target.max_hp = D(990000), D(1000000)
        ally.hp, ally.max_hp = D(1000), D(10000)
        return view if copied else p

    def trace(self, tank, slot, copied):
        view = self.arena_for(tank, slot, copied)
        p, now = self.player, self.now()
        own = 1 if copied else slot
        hits, buffs, heals = [], [], []
        damage, buff, restore = TankActions.damage, TankActions._buff, TankActions.restore_hp

        def record_damage(actor, raw, at, **kw):
            if actor.id == 1 or actor.info.get('owner') == 1:
                if copied or not (tank == 30 and kw.get('periodic') and raw != 900):
                    steal = kw.get('lifesteal', 0)
                    if not copied and tank in (30, 33):
                        steal = 0
                    hits.append((at-now, raw, kw.get('school', 'physical'), bool(kw.get('basic')),
                                 bool(kw.get('periodic')), steal))
            return damage(actor, raw, at, **kw)

        def record_buff(actor, template, at, owner=None, **kw):
            if actor.id == 1 or actor.info.get('owner') == 1:
                if template >= 300000 and template//1000 != 330 and (copied or template not in PASSIVE.get(tank, ())):
                    # Summon IDs depend on the earlier copy and mark packets.
                    recipient = owner if owner is not None else actor.id
                    if recipient == actor.id and actor.info.get('owner') == 1:
                        recipient = actor.info['npc_template']
                    buffs.append((at-now, template, recipient, kw.get('duration')))
            return buff(actor, template, at, owner, **kw)

        def record_heal(actor, amount, at, source=None):
            if actor.id in (1, 3) and tank in (2, 29, 34, 37):
                # Native Hulk regens every 3 s. Hulu's allied pulse also runs
                # every 3 s from spawn, independently of the area.
                if copied or not (tank == 34 and amount == 600 or tank == 37 and (at-now) % 500):
                    heals.append((at-now, actor.id, amount))
            return restore(actor, amount, at, source)

        with patch.object(TankActions, 'damage', record_damage), patch.object(TankActions, '_buff', record_buff), \
                patch.object(TankActions, 'restore_hp', record_heal):
            target = 3 if tank == 31 and slot == 10 else 2
            self.assertTrue(self.press(PLAYER[0]+150, target, slot=own))
            if copied:
                self.assertTrue(view._session['used'])
            if (tank, slot) in ((8, 10), (33, 2)):
                self.tick(700)
                self.assertEqual(self.slot(0), 303131 if tank == 8 else 307321)
                self.assertTrue(self.press(PLAYER[0]+150, 2, slot=0, auto=True))
                self.tick(500)
                if tank == 33:
                    self.assertTrue(self.press(slot=own))
            if (tank, slot) == (3, 2):
                self.tick(1000)
                self.target.damage(300, self.now(), target=p, school='energy')
            if (tank, slot) == (1, 2):
                self.tick(5000)
                # The shield granted by the beam survives until consumed.
                if copied:
                    self.assertTrue(p.has_buff(363102, self.now()))
                    self.target.damage(3500, self.now(), target=p)
            self.tick(12000)
            self.tick(100)
        if copied:
            self.assertIsNone(p.borrowed)
            self.assertFalse(p.borrow_sessions)
            self.assertFalse(p.blocked('attack', self.now()))
            self.assertFalse(p.is_untargetable())
            self.assertEqual(p._speed(self.now()), 150)
        self.assertTrue(hits or buffs or heals)
        return hits, buffs, heals, p.position_at(self.now()), self.target.position_at(self.now())

    def check_cast(self, tank, slot):
        if tank == 32 and slot == 10:
            self.assertIn(10000032, NO_R)
            self.arena_for(tank, slot, True)
            self.assertEqual(self.slot(), 306201)
            self.assertTrue(self.press())
            self.assertGreater(self.player.hp, 5000)
            self.assertIsNone(self.player.borrowed)
            return
        hits, *other = self.trace(tank, slot, False)
        power = D('.99') if slot == 2 else D(1)
        expected = [(at, raw*power, *rest) for at, raw, *rest in hits]
        self.assertEqual(self.trace(tank, slot, True), (expected, *other))

    def test_hulk_retaliation_expires(self):
        self.arena_for(34, 2, True)
        self.assertTrue(self.press())
        p = self.player
        self.tick(1000)
        p.cooldowns[10] = self.now()+5000
        self.target.damage(300, self.now(), target=p, basic=True)
        self.assertEqual(p.cooldowns[10], self.now()+4500)
        for template in (308631, 308641):
            self.assertTrue(p.has_buff(template, self.now()))
        self.tick(7100)
        for template in (308601, 308602, 308603, 308604, 308631, 308641):
            self.assertFalse(p.has_buff(template, self.now()))

    def test_pegasus_kill_reduces_cooldown(self):
        self.arena_for(35, 2, True)
        self.target.hp = D(1)
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
        self.tick(700)
        self.assertFalse(self.target.alive)
        self.assertLessEqual(self.left(), 1500)


def cast_test(tank, slot):
    def test(self):
        self.check_cast(tank, slot)
    return test


for number in TANKS:
    for button, label in ((2, 'ult'), (10, 'r')):
        setattr(ParityTest, f'test_{number:02}_{label}', cast_test(number, button))


class RegressionTest(shared.CopyBase):
    donor = 10000036

    def test_wukong_resume_and_land_or_cancel(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                self.setUp()
                self.copy_ult()
                self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
                self.advance(300)
                shared.ChannelTest.restore(self)
                self.assertTrue(battle_persistence.resume_packets(self.arena))
                self.assertTrue(self.player.is_untargetable())
                if cancel:
                    self.assertTrue(self.option(1))
                self.advance(500)
                self.assertEqual(self.target.has_buff(310312, self.now()), not cancel)
                self.assertFalse(self.player.has_buff(310151, self.now()))
                self.assertFalse(self.player.is_untargetable())
                self.advance(2000)
                self.assertFalse(self.player.borrow_sessions)

    def test_steer_beam_and_darts(self):
        for tank, message, field in ((1, 514, 'dest'), (30, 510, 'aim')):
            with self.subTest(tank=tank):
                self.donor = 10000000+tank
                self.setUp()
                self.target.last_skill = 10
                view = self.copy_ult() if tank == 1 else self.copy()
                self.assertTrue(self.press())
                self.advance(700 if tank == 1 else 100)
                aim = (PLAYER[0], PLAYER[1]+400)
                payload = struct.pack('<I', self.arena.scene_id) + (bytes(4) if message == 510 else b'')
                self.arena.handle_for(1, message, payload+struct.pack('<hh', *aim))
                self.assertEqual(view.channel[field], aim)
                seen = len(self.hits)
                self.advance(400)
                self.assertLessEqual(len(self.hits)-seen, 0 if tank == 1 else 1)

    def test_pea_private_ammo(self):
        self.donor = 10000033
        self.setUp()
        view = self.copy_ult()
        self.target._activity(self.now())  # Leave photosynthesis so the shot hits.
        before = self.player.mp
        self.assertTrue(self.press())
        self.assertEqual(view.mp, 200)
        self.assertEqual(self.player.mp, before - 100)
        view.mp = 15
        self.assertTrue(self.press(slot=0, auto=True))
        self.advance(500)
        self.assertEqual(view.mp, 10)
        self.assertFalse(self.target.has_buff(307121, self.now()))
        self.assertTrue(self.press(slot=0, auto=True))
        self.assertFalse(view.gatling)
        self.assertIsNone(self.player.borrowed)
        self.assertFalse(self.player.has_buff(307301, self.now()))

    def test_pea_bomb_only_pays_kakashis_own_reward(self):
        self.donor = 10000033
        self.setUp()
        self.target.last_skill = 10
        self.copy()
        self.target._activity(self.now())
        self.player.hp = self.player.max_hp/2
        self.player.mp = 10
        hp = self.player.hp
        with patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
            self.assertTrue(self.press(target=self.target.id))
        self.advance(2000)
        self.assertEqual(len(self.hits), 1)
        self.assertEqual(self.player.hp, hp)
        self.assertEqual(self.player.mp, 32)  # two regen ticks and one skill-hit reward


if __name__ == '__main__':
    unittest.main()
