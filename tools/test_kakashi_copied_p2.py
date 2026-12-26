"""Part 2. Run from the repository root with python -m unittest tools.test_kakashi_copied_p2."""
import struct
import unittest
from unittest.mock import patch

from tools import test_kakashi_copied_ult as common
from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks import songoku_data
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.persistence import battle_persistence

X, Y = common.PLAYER

# Each row checks hit count, timestamp of first hit, school, first raw amount
# (1000 attack, before the 99% copy factor), and a characteristic buff.
# The PvE map also has targets around the player. Count only the designated bot.
ULT = {
    39: (5, 290, 'energy', 1700, 313312),
    40: (3, 0, 'physical', 2680, 314303),
    41: (1, 80, 'physical', 4370, 315305),
    42: (4, 650, 'energy', 525, None),
    43: (2, 1360, 'physical', 3000, 317304),
    44: (9, 620, 'physical', 3500, 318313),
    45: (1, 0, 'energy', 3800, 319311),
    46: (14, 200, 'physical', 325, 320211),
    47: (12, 500, 'energy', 750, 321111),
    48: (1, 780, 'physical', 1800, 322322),
    49: (1, 1100, 'energy', 2500 + 1500000, 324313),
    50: (10, 500, 'energy', None, 325607),
    51: (1, 1100, 'physical', 3510, 326312),
    52: (1, 1100, 'energy', None, 327302),
    53: (2, 0, 'physical', 1050, 328304),
}
R = {
    39: (1, 600, 'energy', 2290, 313412),
    40: (2, 0, 'physical', 1000, None),
    41: (4, 1450, 'physical', 750, 315405),
    43: (1, 150, 'physical', 2500, 317103),
    44: (1, 100, 'physical', 1960, 318413),
    47: (1, 250, 'energy', 1550, 321402),
    48: (2, 220, 'physical', 1250, 322404),
    49: (1, 180, 'energy', 1920, 324402),
    50: (1, 3800, 'energy', 3240, 325522),
    51: (1, 4000, 'physical', 2230, 326411),
    52: (10, 720, 'energy', 650, 327401),
}
FALLBACK = {42: 316201, 45: 319201, 46: 320901, 53: 328201}


class _Checks:
    def test_ultimate(self):
        self.check_copy(2)

    def test_r_or_fallback(self):
        self.check_copy(10)

    def check_copy(self, slot):
        n = self.donor - 10000000
        p, t = self.player, self.target
        p.passive_ready_at = 2**60
        p.hp = p.max_hp = D(100000)
        t.last_skill = 10
        ult = slot == 2
        view = self.copy_ult() if ult else self.copy()
        if not ult:
            self.assertEqual(p.mp, 140)
            self.assertEqual(view._session['cooldown'], p.skill_cooldown(10000, 1))
            if n in FALLBACK:
                self.assertEqual(view._session['slot'], 1)
                self.assertEqual(self.slot(), FALLBACK[n])
                self.assertTrue(self.press(X + 150, t.id))
                self.assertTrue(view._session['used'])
                return
        self.assertEqual(view._session['slot'], slot)
        count, first, school, amount, buff = (ULT if ult else R)[n]
        p.mp = 100 if ult else 0
        if n == 52 and not ult:
            self.stand(100)  # Keep the bot nearer than the closest map object.
        times, buffs = [], []
        damage, apply_buff = p.damage, type(view)._buff
        begin = self.now()

        def record(raw, now, **kw):
            if kw.get('target') is t:
                times.append(now - begin)
            return damage(raw, now, **kw)

        def mark(actor, template, now, *args, **kw):
            if actor is view:
                buffs.append(template)
            return apply_buff(actor, template, now, *args, **kw)

        with patch.object(TankActions, 'combat_stat', lambda *args: D(1000)), \
                patch.object(type(view), '_buff', mark), patch.object(p, 'damage', record):
            self.assertTrue(self.press(X + 150, t.id))
            if n == 48 and ult:
                self.assertTrue(p.is_untargetable())
            self.advance(700)
            if (n, slot) in ((48, 2), (50, 10)):
                self.assertEqual(self.slot(), 322311 if ult else 325701)
                mp = p.mp
                self.assertTrue(self.press(X + 150, t.id))
                self.assertEqual(p.mp, mp)
            self.advance(5500, 100)
        self.assertEqual(len(self.hits), count, self.hits)
        self.assertEqual(times[0], first)
        self.assertEqual(self.hits[0][1], school)
        if amount is not None:
            self.assertEqual(self.hits[0][0], D(amount) * (D('.99') if ult else 1))
        if buff is not None:
            self.assertIn(buff, buffs)
        if n == 40:
            self.assertEqual(self.hits[1][1], 'true')
            self.assertNotIn(314112, buffs)
        if n == 47 and ult:
            self.assertEqual(times, [500, 1000, 1500, 2000, 2500, 2500, 3000, 3500, 4000, 4500, 5000, 5000])
        if n == 52 and not ult:
            self.assertEqual(times, list(range(720, 5221, 500)))
        if n == 51 and ult:
            self.assertEqual(self.slot(0), 326331)
            self.advance(11000, 100)
        self.assertIsNone(p.borrowed)
        # Copy and first use each leave one shock after three seconds.
        self.assertEqual(p.shocks, 2)
        self.assertEqual(self.slot(0), 330161)
        self.assertEqual(self.slot(), 330201)


# One unittest for each tank and button so a failure cannot mask later tanks.
for number in range(39, 54):
    name = f'Tank{number}Test'
    globals()[name] = type(name, (_Checks, common.CopyBase),
                           {'donor': 10000000 + number, '__module__': __name__})


class ResumeTest(common.CopyBase):
    donor = 10000042

    def test_final_stage_beam_uses_the_copied_stage(self):
        self.target.info['songoku_stage'] = 4
        view = self.copy_ult()
        self.target.info['songoku_stage'] = 0
        self.assertEqual(view.stage, 4)
        power = self.player.combat_stat('iEgAtk', self.now())
        self.assertTrue(self.press(X + 150, self.target.id))
        self.advance(240)
        self.assertFalse(self.hits)
        self.advance(1700)
        self.assertEqual(len(self.hits), 8)
        self.assertEqual(sum(hit[0] for hit in self.hits), power * songoku_data.BEAM_DAMAGE[-1] * D('.99'))
        self.assertIsNone(self.player.borrowed)

    def test_songoku_native_and_copied_windups(self):
        self.copy_ult()
        self.assertTrue(self.press(X + 150, self.target.id))
        self.target.cooldowns[2] = 0
        self.assertTrue(self.target.cast(2, self.target.position, self.player.position, 1, self.now()))
        self.advance(300)
        common.ChannelTest.restore(self)
        self.assertTrue(self.target.ready)
        self.assertTrue(executor(self.player, 1).ready)
        self.assertTrue(battle_persistence.resume_packets(self.arena))
        self.advance(1600)
        self.assertFalse(self.player.borrow_sessions)
        self.assertIsNone(self.target.active_beam)


class PumpkinTest(common.CopyBase):
    donor = 10000052

    def test_ghosts_finish_after_reconnect(self):
        self.player.hp = self.player.max_hp = D(10**6)
        self.copy_ult()
        power = self.player.combat_stat('iEgAtk', self.now())
        self.assertTrue(self.press(X + 150, self.target.id))
        self.advance(300)
        common.ChannelTest.restore(self)
        self.assertTrue(battle_persistence.resume_packets(self.arena))
        self.advance(7000, 100)
        ghosts = [a for a in self.arena.actors.values() if a.info.get('borrow_session') == 1]
        self.assertEqual(len(ghosts), 6)
        self.assertEqual({D(g.stats['iEgAtk']) for g in ghosts}, {power * D('.99')})
        self.advance(10000, 100)
        self.assertFalse(any(g.alive for g in ghosts))
        self.assertFalse(self.player.borrow_sessions)


class GiongTest(common.CopyBase):
    donor = 10000043

    def test_three_longer_basics_then_normal(self):
        self.target.last_skill = 10
        view = self.copy()
        normal = self.player.fire_interval(self.now())
        self.press(X + 150, self.target.id)
        self.advance(300)
        self.assertLess(self.player.fire_interval(self.now()), normal)
        with patch.object(self.player, 'shoot', wraps=self.player.shoot) as shots:
            for left in (2, 1, 0):
                self.assertTrue(self.press(X + 150, slot=0, auto=True))
                self.assertEqual(shots.call_args.args[0], 330100)
                self.assertEqual(shots.call_args.kwargs['range_multiplier'], D('1.25'))
                self.assertEqual(view.enhanced_count, left)
                self.advance(1000, 100)
            self.assertIsNone(self.player.borrowed_basic(self.now()))
            self.assertEqual(self.player.fire_interval(self.now()), normal)


class SonTinhTest(common.CopyBase):
    donor = 10000051

    def test_boulder_keeps_slow_and_ignores_armor_without_passive_lifesteal(self):
        self.copy_ult()
        self.assertTrue(self.press(X + 150, self.target.id))
        self.advance(2800)
        self.stand(150)
        self.assertEqual(self.slot(0), 326331)
        with patch.object(self.player, 'damage', wraps=self.player.damage) as damage:
            self.assertTrue(self.press(X + 150, slot=0, auto=True))
            self.advance(800)
            hits = [call.kwargs for call in damage.call_args_list if call.kwargs['target'] is self.target]
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]['ignore_armor'])
        self.assertEqual(hits[0]['lifesteal'], 0)
        self.assertTrue(self.target.has_buff(326332, self.now()))
        self.assertFalse(self.target.has_buff(326112, self.now()))


class LuffyTest(common.CopyBase):
    donor = 10000046

    def test_turn_and_release_gatling(self):
        self.target.info['luffy_gear'] = 3
        view = self.copy_ult()
        self.assertEqual(view.gear, 3)
        self.assertTrue(self.press(X + 150, self.target.id))
        self.advance(60)
        for dest in ((X, Y + 300), (-1, -1)):
            self.arena.handle_for(1, 514, struct.pack('<Ihh', self.arena.scene_id, *dest))
            if dest[0] > 0:
                self.assertEqual(view.channel['aim'], dest)
                self.advance(400)
                self.assertFalse(self.hits)
        self.assertIsNone(view.channel)
        self.assertIsNone(self.player.borrowed)


class NarutoTest(common.CopyBase):
    donor = 10000044

    def test_native_r_still_costs_25(self):
        t = self.target
        t.mp = 24
        t.cooldowns[10] = 0
        self.assertFalse(t.cast(10, t.position, self.player.position, 1, self.now()))
        t.mp = 25
        self.assertTrue(t.cast(10, t.position, self.player.position, 1, self.now()))
        self.assertEqual(t.mp, 0)

    def test_ten_chakra_covers_a_missed_r(self):
        self.target.last_skill = 10
        self.player.mp = 10
        self.player.cooldowns[1] = 0
        with patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
            self.assertTrue(self.press(X + 150, self.target.id))
        self.assertEqual(self.player.mp, 0)
        self.advance(320)
        self.assertTrue(self.press(X - 100, 0))
        self.assertEqual(self.player.mp, 0)
        self.advance(200)
        self.assertFalse(self.hits)
        self.assertFalse(self.player.has_buff(318414, self.now()))


if __name__ == '__main__':
    unittest.main()
