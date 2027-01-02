"""One copy is used twice, with 75% of the donor's cooldown in between; Ichigo's copy lends his empowered attack.

Run from the project root:  python -m unittest tools.test_kakashi_two_uses -v
"""
import struct
import unittest
from unittest.mock import patch

from tools.test_kakashi_borrowed_e import COPY, PLAYER
from tools.test_kakashi_copied_ult import HOLD, ChannelTest, CopyBase, GiveUpTest
from bangbang.engine.battle_runtime import tank_action_classes
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.borrowing import borrowed_e_rules
from bangbang.persistence import battle_persistence
from bangbang.persistence.template_repo import table_row

CANCEL, KIEM, KIEM_AP = 330213, 339111, 339121


def second_ready(test):
    """Skip the wait for the second use."""
    session = test.player.borrow_sessions.get(test.player.borrowed)
    if session and session.get('uses') == 1: session['ready_at'] = test.now()


class WaitTest(CopyBase):
    lent = 2

    def wait(self):
        session = self.player.borrow_sessions[self.player.borrowed]
        self.assertEqual(session['uses'], 1)
        self.assertEqual(struct.unpack_from('<IBbQ', self.player._cooldown(1)[1])[3], session['ready_at'], 'shown on the button')
        return session['ready_at']-self.now()

    def finish_first(self):
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
        for _ in range(2000):
            session = self.player.borrow_sessions.get(self.player.borrowed)
            if session and session.get('uses') == 1: return
            self.advance(20)
        self.fail('the first use never ended')

    def test_the_second_use_waits_75_percent_of_the_donors_cooldown(self):
        # Table value, own number in code, charges (Ichigo's E is 8 s), R, ultimate, Naruto's fixed ultimate.
        for tank, slot, full in ((10000050, 1, None), (10000044, 1, 7500), (10000064, 1, 8000),
                                 (10000064, 10, None), (10000050, 2, None), (10000044, 2, 36000)):
            with self.subTest(tank=tank, slot=slot):
                self.donor = tank; self.setUp(); self.target.last_skill = slot
                self.copy_ult() if slot == 2 else self.copy()
                if full is None:
                    skill = self.player.borrow_sessions[self.player.borrowed]['base_skill']
                    full = int(table_row('SkillTemplate_table.xml', nId=skill)['iCoolTime'])
                self.player.mp = 200; self.finish_first()
                left = self.wait()
                self.assertAlmostEqual(left, full*3//4, delta=20)
                self.stand(150); self.player.mp = 200
                self.advance(left-60, 100)
                self.tick((left-60) % 100)  # advance() only steps through whole intervals.
                self.stand(150); self.player.mp = 200
                self.assertFalse(self.press(PLAYER[0]+150, self.target.id), 'too early')
                self.advance(120); self.player.mp = 200; self.stand(150)
                self.assertTrue(self.press(PLAYER[0]+150, self.target.id), 'on time')

    def test_a_kill_reset_also_opens_the_second_use(self):
        self.donor = 10000056; self.setUp(); self.copy_ult(); self.finish_first()
        first = min(s for s in self.player.borrow_sessions)
        self.assertGreater(self.wait(), 5000)
        self.player.refund_second(self.player.borrow_sessions[first], 10**9, self.now())
        self.assertEqual(self.wait(), 0)

    def test_the_wait_survives_a_checkpoint_and_can_be_given_up(self):
        self.copy(); self.finish_first(); left = self.wait()
        ChannelTest.restore(self); self.assertEqual(self.wait(), left)
        self.option(1); self.assertIsNone(self.player.borrowed)


class TwoUsesTest(CopyBase):
    donor, lent = 10000050, 2

    def test_e_works_twice_from_one_copy(self):
        self.copy(); skill, mp = self.slot(), self.player.mp
        due = self.player.cooldowns[1]
        self.assertEqual(self.layers(self.player, HOLD), 1)
        self.assertTrue(self.press()); self.advance(20)
        for _ in range(30):
            if self.layers(self.player, HOLD) == 2: break
            self.advance(100)
        self.assertEqual((self.slot(), self.layers(self.player, HOLD)), (skill, 2))
        second_ready(self)
        self.assertTrue(self.press()); self.advance(3000)
        self.assertIsNone(self.player.borrowed)
        self.assertEqual((self.slot(), self.layers(self.player, HOLD)), (COPY, 0))
        self.assertEqual(self.player.cooldowns[1], due, 'one background cooldown for both')

    def test_a_repeated_packet_does_not_spend_the_second_use(self):
        self.donor = 10000047; self.setUp()
        self.copy(); self.press()
        for _ in range(100):
            if self.layers(self.player, HOLD) == 2: break
            self.advance(20)
        self.assertFalse(self.press()); self.assertEqual(self.layers(self.player, HOLD), 2)
        second_ready(self); self.assertTrue(self.press())

    def test_every_ultimate_use_costs_100_and_the_second_adds_no_cooldown(self):
        self.copy_ult(); self.player.mp = 200
        self.assertTrue(self.press(PLAYER[0]+150)); self.assertLess(self.player.mp, 130)
        due = self.player.cooldowns[1]; self.advance(5000, 100)
        self.assertEqual(self.layers(self.player, HOLD), 4)
        second_ready(self); self.player.mp = 99; self.assertFalse(self.press(PLAYER[0]+150))
        self.player.mp = 100; self.assertTrue(self.press(PLAYER[0]+150))
        self.assertEqual(self.player.cooldowns[1], due)

    def test_both_uses_can_be_given_up_at_any_time(self):
        self.copy(); self.option(1)
        self.assertIsNone(self.player.borrowed); self.assertEqual(self.left(), 5000)
        self.assertTrue(self.player.has_buff(CANCEL, self.now()))
        self.advance(900, 100); self.assertFalse(self.player.has_buff(CANCEL, self.now()))
        self.copy(); self.press(); self.advance(3000, 100)
        self.assertEqual(self.layers(self.player, HOLD), 2)
        left = self.left(); self.option(1)
        self.assertEqual((self.player.borrowed, self.left()), (None, left), 'no discount after a use')
        self.assertTrue(self.player.has_buff(CANCEL, self.now()))

    def test_giving_up_a_channel_shows_it(self):
        self.channel(); self.advance(500); self.assertTrue(self.option(1))
        self.assertIsNone(self.player.copying)
        self.assertTrue(self.player.has_buff(CANCEL, self.now()))

    def test_checkpoint_keeps_the_second_use(self):
        self.copy(); self.press(); self.advance(3000, 100)
        ChannelTest.restore(self)
        self.assertEqual(self.layers(self.player, HOLD), 2)
        second_ready(self); self.assertTrue(self.press()); self.advance(3000, 100)
        self.assertIsNone(self.player.borrowed)


def every(part, slot):
    """Both uses of every donor's skill, then no trace of the copy on Kakashi."""
    def test(self):
        tanks = sorted(t for t in tank_action_classes() if t != 10000055)
        banned = borrowed_e_rules.NO_ULT if slot == 2 else borrowed_e_rules.NO_R
        for tank in [t for t in tanks if t not in banned][part::3]:
            with self.subTest(tank=tank):
                self.donor = tank; self.setUp()
                if tank == 10000073: self.target.camp = self.player.camp
                self.player.passive_ready_at = 2**60
                self.player.max_hp = self.player.hp = D(10**6)
                self.target.last_skill = slot
                self.copy_ult() if slot == 2 else self.copy()
                self.player.remove_buff(330122, self.now())
                self.player.blinks, self.player.shocks = [], 0
                before = GiveUpTest.body(self)
                for layers in ((4, 0) if slot == 2 else (2, 0)):
                    # The donor's own seal lasts as long as the first use works.
                    for _ in range(70):
                        self.player.mp = 200; self.stand(150); second_ready(self)
                        used = (self.press(PLAYER[0]+150, self.target.id) or
                                self.press(PLAYER[0]+150, self.player.id))
                        if used or layers: break
                        self.advance(100)
                    self.assertTrue(used, layers)
                    for step in range(300):
                        session = self.player.borrow_sessions.get(self.player.borrowed)
                        if session is None or not session['used']: break
                        self.advance(100)
                        if tank == 10000101: self.press(PLAYER[0]+150, slot=0)  # The scope waits for its shots.
                        if tank == 10000033 and step == 20: self.press(PLAYER[0]+150)  # Second press stops the gatling.
                    self.assertEqual(self.layers(self.player, HOLD), layers)
                    self.advance(400)
                self.assertIsNone(self.player.borrowed)
                for _ in range(80):
                    if not self.player.borrow_sessions: break
                    # Held until it is spent; Iron Man's shield until it breaks.
                    for kept in (KIEM, 363102): self.player.remove_buff(kept, self.now())
                    self.advance(500, 100)
                self.assertEqual(self.player.borrow_sessions, {})
                GiveUpTest.undo_enemy(self); self.player.remove_buff(330122, self.now())
                self.player.blinks, self.player.shocks = [], 0
                self.assertEqual(GiveUpTest.body(self), before)
    return test


class LongModeTest(CopyBase):
    donor, lent = 10000033, 2

    def test_a_mode_without_a_time_limit_keeps_its_button(self):
        self.copy_ult(); self.assertTrue(self.press()); self.advance(30000, 500)
        self.assertEqual(self.slot(), 307311)
        self.player.mp = 100; self.assertTrue(self.press(), 'the button still stops it')
        self.assertFalse(self.player.blocked('move', self.now()))
        self.assertEqual(self.layers(self.player, HOLD), 4)


class EveryUltTwiceTest(CopyBase):
    lent = 2
    test_a, test_b, test_c = (every(n, 2) for n in range(3))


class EveryRTwiceTest(CopyBase):
    lent = 2
    test_a, test_b, test_c = (every(n, 10) for n in range(3))


class IchigoTest(CopyBase):
    donor, lent = 10000064, 2

    def step(self):
        self.stand(300); second_ready(self)
        self.assertTrue(self.press(PLAYER[0]+300, self.target.id)); self.advance(400)
        self.target.remove_buff(339210, self.now())

    def basics(self):
        return [hit for hit in self.hits if hit[2]]

    def test_e_lends_the_slash_before_any_shock(self):
        self.copy(); self.step()
        self.assertEqual((self.layers(self.player, KIEM), self.slot(0)), (1, KIEM_AP))
        self.assertEqual(struct.unpack_from('<IBbQ', self.player._cooldown(0)[1])[3], 0, 'ready at once')
        self.player.shocks = 3; self.player._sync_charges(self.now())
        blinks = len(self.player.blinks); self.assertGreater(blinks, 0)
        self.stand(150); self.hits.clear(); self.player.cooldowns[0] = self.now()+5000
        self.assertTrue(self.press(PLAYER[0]+300, slot=0))
        self.assertEqual(self.basics()[0][1], 'physical')
        self.assertEqual((self.player.shocks, len(self.player.blinks)), (3, blinks))
        self.assertEqual(self.layers(self.player, KIEM), 0)
        self.assertNotEqual(self.slot(0), KIEM_AP, 'the shocks are back')

    def test_two_uses_make_one_double_slash(self):
        self.copy(); self.step(); self.step()
        self.assertEqual(self.layers(self.player, KIEM), 2)
        self.stand(150); self.hits.clear(); self.press(PLAYER[0]+300, slot=0)
        self.assertEqual(len(self.basics()), 2)
        self.advance(6000, 100); self.assertEqual(self.player.borrow_sessions, {})

    def test_auto_fire_keeps_kakashis_gun_and_the_slash(self):
        self.copy(); self.step(); self.stand(300); self.hits.clear()
        self.player.cooldowns[0] = 0
        self.assertTrue(self.press(PLAYER[0]+300, slot=0, auto=True)); self.advance(600)
        self.assertEqual([hit[1] for hit in self.basics()], ['energy'])
        self.assertEqual(self.layers(self.player, KIEM), 1)

    def test_r_lends_it_too(self):
        self.target.last_skill = 10; self.copy(); self.stand(150)
        self.assertTrue(self.press()); self.advance(900)
        self.assertEqual((self.layers(self.player, KIEM), self.slot(0)), (1, KIEM_AP))

    def test_bankai_makes_it_super_and_auto_fire_does_not_spend_it(self):
        self.copy_ult(); self.assertTrue(self.press()); self.advance(200)
        self.assertEqual((self.layers(self.player, KIEM), self.layers(self.player, 339131)), (1, 1))
        self.player.cooldowns[0] = 0
        self.assertTrue(self.press(slot=0, auto=True))
        self.assertEqual(self.layers(self.player, KIEM), 1)
        self.assertTrue(self.press(slot=0))
        self.assertEqual(self.layers(self.player, KIEM), 0)

    def test_death_and_reconnect(self):
        self.copy(); self.step(); ChannelTest.restore(self)
        self.assertEqual((self.layers(self.player, KIEM), self.slot(0)), (1, KIEM_AP))
        self.assertTrue(battle_persistence.resume_packets(self.arena))
        self.player.passive_ready_at = 2**60
        self.player.commit_hp(D(0), self.now()); self.advance(100)
        self.assertEqual(self.layers(self.player, KIEM), 0)


if __name__ == '__main__':
    unittest.main()
