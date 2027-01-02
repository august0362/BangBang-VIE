"""Kakashi's copied E must be the donor's current E, without the donor's passives.

Run from the project root:  python -m unittest tools.test_kakashi_borrowed_e -v
"""
import random
import struct
import unittest
from unittest.mock import patch

from tools.test_ichigo_assassin_rules import Base as _Base
from bangbang.engine.battle_runtime import BattleArena, TankActions, tank_action_classes
from bangbang.engine.combat_math import D
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks import kakashi, luffy_data, naruto, songoku_data
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor

KAKASHI = 10000055
COPY = 330201
PLAYER = (620, 1180)  # 950 px of open ground to the right on this map.


def bot(tank):
    return dict(object_id=2, acct_id=1234, tank_id=tank, tank_level=1, name='Opponent', side='enemies')


class BorrowedBase(_Base):
    tank_id = KAKASHI
    donor = 10000019
    extra = ()  # More opponents, by tank id.

    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=self.tank_id, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[bot(self.donor), *(dict(bot(t), object_id=3+i, acct_id=2000+i)
                                                 for i, t in enumerate(self.extra))])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player, self.target = self.arena.player, self.arena.bot
        p = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        p.start(); self.addCleanup(p.stop)
        self.target.max_hp = self.target.hp = D(10**7)
        self.hits = []
        real = self.player.damage
        def damage(raw, now, **kw):
            if kw.get('target') is self.target:
                self.hits.append((raw, kw.get('school') or 'physical', bool(kw.get('basic'))))
            return real(raw, now, **kw)
        self.player.damage = damage
        self.stand(150)

    def stand(self, distance):
        self.player.position, self.player.motion = PLAYER, None
        self.target.position, self.target.motion = (PLAYER[0]+distance, PLAYER[1]), None

    def press(self, x=PLAYER[0]+400, target=0, slot=1, auto=False):
        request = struct.pack('<IIBhh', self.arena.scene_id, target, slot, x, PLAYER[1]) + b'\x01'*auto
        return self.arena.handle_for(self.player.id, 503, request)

    def slot(self, slot=1):
        return struct.unpack_from('<I', self.player._cooldown(slot)[1])[0]

    lent = 1  # Most cases look at one use; a real copy has two.

    def uses(self, count):
        session = self.player.borrow_sessions[self.player.borrowed]
        self.assertEqual(session['uses'], 2)
        if count == 1: del session['uses']

    def copy(self):
        """Copy the opponent through the real input, then wait for the guard."""
        self.player.mp = 150
        self.player.cooldowns[1] = 0
        # Some donors start the match in stealth.
        with patch.object(self.target, 'is_untargetable', return_value=False), \
                patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
            self.press(self.target.position_at(self.now())[0], self.target.id)
        self.assertIsNotNone(self.player.borrowed)
        self.uses(self.lent)
        self.tick(320)
        self.stand(150)
        return executor(self.player, self.player.borrowed)


class LuffyCopyTest(BorrowedBase):
    donor = luffy_data.TANK_ID

    def test_dash_then_recast_uses_the_copied_gear(self):
        for gear, profile in enumerate(luffy_data.GEARS):
            with self.subTest(gear=gear):
                self.setUp()
                self.target.info['luffy_gear'] = gear
                speed = self.player._speed(self.now())
                self.copy()
                self.target.info['luffy_gear'] = 0  # Later changes do not matter.
                self.assertEqual(self.slot(), luffy_data.DASH)
                self.stand(700)
                begin = self.now()
                self.assertTrue(self.press())
                start, dest, _, end = self.player.motion
                self.assertEqual((dest[0]-start[0], self.player.motion_kind), (profile.dash_range, 1))
                self.assertAlmostEqual(end-begin, profile.dash_range*1000/profile.dash_speed, delta=1)
                self.assertEqual(self.hits, [], 'the dash alone does not hit')
                self.assertEqual(self.slot(), luffy_data.PUNCH)
                self.assertFalse(self.press(), 'no punch before the dash ends')
                self.tick(end-begin+20)
                self.assertEqual(self.player._speed(self.now()), speed, 'Gear movement is not lent')
                self.stand(150)
                self.assertTrue(self.press())
                self.assertEqual(self.slot(), COPY, 'the chain is over')
                self.assertEqual(self.player._speed(self.now()), 0)
                self.tick(profile.windup_ms-1)
                self.assertEqual(self.hits, [], 'wind-up')
                self.tick(1)
                power = self.player.combat_stat('iAttack', self.now())*profile.punch_power
                self.assertEqual(self.hits, [(power, 'physical', False)])
                start, dest = self.target.motion[:2]
                self.assertEqual(dest[0]-start[0], profile.push)
                self.assertTrue(self.target.has_buff(320311, self.now()))
                self.tick(profile.recovery_ms)
                self.assertEqual(self.player._speed(self.now()), speed)
                end = self.target.motion[3]
                self.tick(end-self.now())
                stun = self.target.active_buffs[(self.target.id, 320411)]
                self.assertEqual(stun[1]-end, profile.punch_stun_ms)

    def test_expired_window_returns_the_copy_button(self):
        self.copy()
        self.stand(700)
        self.assertTrue(self.press())
        self.tick(luffy_data.RECAST_MS-20)
        self.assertEqual(self.slot(), luffy_data.PUNCH)
        self.tick(20)
        self.assertEqual(self.slot(), COPY)
        self.assertIsNone(self.player.borrowed)
        self.assertEqual(self.hits, [])
        self.tick(100)
        self.assertEqual(self.player.borrow_sessions, {})

    def test_only_e_is_lent(self):
        self.target.info['luffy_gear'] = 3
        self.copy()
        energy, space = self.player.mp, self.now()+20000
        self.player.cooldowns[2] = space
        self.stand(700)
        self.press(); self.tick(400); self.stand(150); self.press(); self.tick(200)
        self.assertEqual(len(self.hits), 1)
        self.assertEqual(self.player.cooldowns[2], space, 'the Gatling refund stays with Luffy')
        self.assertNotIn('luffy_gear', self.player.info)
        self.assertLess(self.player.mp-energy, 25, 'no Luffy energy regeneration')
        lent = (*luffy_data.FORM_MARKERS[1:], *luffy_data.HAKI_MARKERS, luffy_data.PASSIVE)
        self.assertFalse([t for t in lent if self.player.has_buff(t, self.now())])

    def test_stun_cancels_the_punch(self):
        self.copy()
        self.stand(700)
        self.press(); self.tick(400); self.stand(150); self.press()
        self.target._buff(kakashi.STUN_BUFF, self.now(), self.player.id, duration=500)
        self.tick(600)
        self.assertEqual(self.hits, [])
        self.assertGreater(self.player._speed(self.now()), 0)

    def test_checkpoint_keeps_the_second_press(self):
        from bangbang.persistence.battle_persistence import dump_arena, restore_arena
        self.target.info['luffy_gear'] = 2
        self.copy()
        self.stand(700)
        self.press(); self.tick(500)
        del self.player.damage
        restored = restore_arena(self.arena.state, dump_arena(self.arena), clock=self.clock)
        player = restored.player
        view = executor(player, player.borrowed)
        self.assertEqual((view.gear, self.slot()), (2, luffy_data.PUNCH))
        self.assertEqual(struct.unpack_from('<I', player._cooldown(1)[1])[0], luffy_data.PUNCH)
        restored.tick(self.clock.advance(3000))
        self.assertIsNone(player.borrowed)


class SongokuCopyTest(BorrowedBase):
    donor = songoku_data.TANK_ID

    def test_teleport_uses_the_copied_form(self):
        for stage, windup in enumerate(songoku_data.TELEPORT_WINDUPS):
            with self.subTest(stage=stage):
                self.setUp()
                self.target.info['songoku_stage'] = stage
                self.copy()
                self.assertEqual(self.slot(), songoku_data.TELEPORT)
                self.stand(songoku_data.TELEPORT_RANGES[stage]-2)
                self.assertTrue(self.press(self.target.position[0], self.target.id))
                self.assertEqual(self.slot(), COPY)
                self.tick(windup-1)
                self.assertEqual((self.player.position, self.hits), (PLAYER, []))
                self.tick(1)
                self.assertGreater(self.player.position[0], PLAYER[0]+200)
                power = self.player.combat_stat('iEgAtk', self.now())*songoku_data.TELEPORT_DAMAGE[stage]
                self.assertEqual(self.hits, [(power, 'energy', False)])
                self.assertTrue(self.target.has_buff(316213, self.now()))
                self.assertNotIn('songoku_stage', self.player.info)

    def test_ground_teleport_and_range(self):
        self.copy()
        self.stand(700)
        self.assertTrue(self.press(PLAYER[0]+800))
        self.tick(600)
        self.assertLessEqual(self.player.position[0], PLAYER[0]+songoku_data.TELEPORT_RANGES[0]+1)
        self.assertGreater(self.player.position[0], PLAYER[0]+200)
        self.assertEqual(self.hits, [])

    def test_failed_teleport_is_refunded(self):
        self.copy()
        self.assertTrue(self.press())
        with patch.object(TankActions, 'effect_blocked', return_value=True):
            self.tick(600)
        self.assertEqual(self.player.position, PLAYER)
        self.assertLessEqual(self.player.cooldowns[1], self.now())


class NarutoCopyTest(BorrowedBase):
    donor = 10000044

    def shoot(self):
        self.stand(150)
        self.player.cooldowns[0] = 0
        self.assertTrue(self.press(slot=0))
        return self.tick(300)

    def markers(self, packets):
        rows = [struct.unpack_from('<IIIBII', body) for code, body in packets if code == 1558]
        return [(row[0], row[3], row[5]) for row in rows if row[1] == 318215]

    def test_four_marks(self):
        self.copy()
        self.assertTrue(self.press())
        slows = []
        for count in (1, 2, 3):
            self.assertEqual(self.markers(self.shoot()), [(self.target.id, count, naruto.CLONE_MARK_MS)])
            slows += [t for t in (318212, 318213, 318214) if self.target.has_buff(t, self.now())]
        self.assertEqual(slows, [318212, 318213, 318214])
        self.hits.clear(); mp = self.player.mp
        self.assertEqual(self.markers(self.shoot()), [(self.target.id, 4, 1000)])
        self.assertEqual(self.hits[1:], [(self.target.max_hp*D('.08'), 'true', False)])
        self.assertTrue(self.hits[0][2])
        self.assertEqual(self.player.mp, mp, 'no chakra from basics, no Kakashi skill passive')
        self.assertTrue(self.target.has_buff(318216, self.now()))

    def test_marks_outlive_the_slow_and_can_be_cleansed(self):
        self.copy(); self.press()
        self.shoot(); self.tick(2500)
        self.assertEqual(self.markers(self.shoot())[0][1], 2, 'the mark lasts 4.5 s')
        self.assertFalse(self.target.has_buff(318213, self.now()), 'the slow restarted')
        self.shoot()
        self.tick(1000)
        self.assertEqual([row[1] for row in self.markers(self.target.cleanse(self.now()))], [0])
        self.shoot()
        view = self.player.borrowed_views()[0]
        self.assertEqual([mark['count'] for mark in view.e_hits.values()], [1])

    def test_marks_stay_cleansable_after_the_last_shot(self):
        self.copy(); self.press()
        for _ in range(3): self.shoot()
        self.target.cleanse(self.now()); self.shoot(); self.tick(1000)
        self.assertFalse(self.player.has_buff(318201, self.now()))
        self.assertEqual(len(self.markers(self.target.cleanse(self.now()))), 1)
        self.tick(5000)
        self.assertEqual(self.player.borrow_sessions, {})


class DonorEffectTest(BorrowedBase):
    """What belongs to each donor's E, and what is only its passive."""

    def lend(self, number, distance=150):
        self.donor = 10000000+number
        self.setUp()
        self.view = self.copy()
        self.stand(distance)
        self.hits.clear()

    def power(self, key='iAttack'):
        return self.player.combat_stat(key, self.now())

    def basic(self, wait=400, auto=False):
        self.player.cooldowns[0] = 0
        self.assertTrue(self.press(slot=0, auto=auto))
        self.tick(wait)

    def test_night_wing_empowers_a_full_basic(self):
        self.lend(114)
        self.assertTrue(self.press())
        self.tick(600); self.stand(150)
        self.basic()
        self.assertEqual(self.hits[0], (self.power()*D('1.5'), 'physical', True))

    def test_star_lord_cuts_all_three_cooldowns(self):
        self.lend(89, 320)
        self.player.cooldowns[2] = self.player.cooldowns[10] = later = self.now()+20000
        self.assertTrue(self.press(PLAYER[0]+320))
        e = self.player.cooldowns[1]
        self.tick(1500)
        self.assertTrue(self.hits)
        self.assertEqual([self.player.cooldowns[s] for s in (1, 2, 10)], [e-1000, later-1000, later-1000])

    def test_thuy_tinh_wall_leaves_two_marks(self):
        self.lend(79)
        self.assertTrue(self.press(PLAYER[0]+150))
        self.tick(1000)
        self.assertEqual(len(self.hits), 1)
        self.assertTrue(self.target.has_buff(353201, self.now()))

    def test_stone_god_shield_comes_once_with_the_cast(self):
        self.lend(109)
        given, real = [], TankActions.add_shield
        def add_shield(actor, template, amount, now, **kw):
            given.append((actor.id, template, amount))
            return real(actor, template, amount, now, **kw)
        with patch.object(TankActions, 'add_shield', add_shield):
            self.assertTrue(self.press())
            self.tick(9000)
        self.assertEqual([row for row in given if row[0] == self.player.id],
                         [(self.player.id, 384111, self.player.max_hp*D('.05'))])

    def test_kurumi_third_e_is_the_strong_one(self):
        self.lend(95)
        raws = []
        for turn in range(3):
            if turn: self.copy()
            self.hits.clear()
            self.assertTrue(self.press(PLAYER[0]+150))
            self.tick(700); self.stand(150)
            if not self.hits: self.basic(700)
            raws.append(max(h[0] for h in self.hits)/self.power())
        self.assertEqual(raws, [D('2.25'), D('2.25'), D('4.5')])

    def test_zoro_copy_has_two_independent_dashes_without_recast(self):
        with patch.object(self, 'lent', 2):
            self.lend(77, 300)
        self.assertTrue(self.press(PLAYER[0]+456))
        self.tick(100)
        self.assertFalse(self.player.has_buff(351204, self.now()))
        self.assertFalse(self.player.has_buff(351431, self.now()))
        self.assertEqual(self.slot(), 351201)
        self.assertEqual(self.hits, [(self.power('iAttack')*D('1.656'), 'physical', False)])
        self.assertIsNotNone(self.player.borrowed, 'Kakashi keeps the second use of copied E')
        self.hits.clear()
        session = self.player.borrow_sessions[self.player.borrowed]
        self.assertEqual(session['uses'], 1)
        self.assertFalse(self.press(PLAYER[0]+456), 'there is no immediate follow-up slash')
        self.tick(session['ready_at'] - self.now() + 20)
        self.stand(200)
        self.assertTrue(self.press(PLAYER[0]+456))
        self.tick(100)
        self.assertEqual(self.player.position_at(self.now()), (PLAYER[0]+456, PLAYER[1]))
        self.assertEqual(self.hits, [(self.power('iAttack')*D('1.656'), 'physical', False)])
        self.assertFalse(self.player.has_buff(351431, self.now()))
        self.assertEqual(self.slot(), COPY)

    def test_passives_stay_with_ox_sniper_and_fire_god(self):
        self.lend(103)
        self.assertTrue(self.press()); self.tick(1500)
        self.assertEqual([t for t in (378131, 378502) if self.player.has_buff(t, self.now())], [])
        self.assertFalse(self.target.has_buff(378503, self.now()))
        self.lend(101)
        hidden = patch.object(self.target, 'is_untargetable', return_value=False)  # His opening stealth.
        hidden.start(); self.addCleanup(hidden.stop)
        for turn in range(2):
            if turn: self.copy()
            self.assertTrue(self.press()); self.tick(700)
            self.assertFalse(self.target.has_buff(376410, self.now()))
            self.stand(150)
        self.assertEqual([h[1] for h in self.hits], ['physical']*2)
        self.lend(105)
        self.assertTrue(self.press())
        self.assertFalse(self.player.has_buff(380111, self.now()))

    def test_assassin_stealth_and_the_shot_after_it(self):
        self.lend(48)
        self.assertTrue(self.press())
        self.assertFalse(self.player.is_untargetable(), 'still fading out')
        self.tick(3000); self.stand(150)
        self.assertTrue(self.player.is_untargetable())
        self.basic(auto=True)  # A click would spend one of K's own charges instead.
        self.assertFalse(self.player.is_untargetable(), 'a shot ends the stealth')
        self.assertEqual(self.hits, [(self.power('iEgAtk')*D('1.5'), 'energy', True)])
        self.hits.clear(); self.tick(3000); self.stand(150)
        self.basic(auto=True)
        self.assertEqual(self.hits, [(self.power('iEgAtk'), 'energy', True)])

    def test_panda_and_teddy_work_while_stunned(self):
        for number, usable in ((3, True), (32, True), (47, False)):
            with self.subTest(number=number):
                self.lend(number)
                self.target._buff(kakashi.STUN_BUFF, self.now(), self.player.id, duration=1500)
                self.press()
                self.assertEqual(self.view._session['used'], usable)
        self.lend(3)
        self.target._buff(kakashi.STUN_BUFF, self.now(), self.player.id, duration=1500)
        self.view = None
        self.player.borrowed = None
        self.player.cooldowns[1] = 0
        self.press(self.target.position[0], self.target.id)
        self.assertIsNone(self.player.borrowed, 'copying itself still needs K to be free')

    def test_silence_lets_the_copied_dash_finish_and_a_stun_does_not(self):
        silence = 416202
        for number in (34, 40):
            for template, stops in ((silence, False), (kakashi.STUN_BUFF, True)):
                with self.subTest(number=number, template=template):
                    self.lend(number, 700)
                    self.assertTrue(self.press())
                    self.tick(60)
                    self.target._buff(template, self.now(), self.player.id, duration=500)
                    self.assertTrue(self.player.has_buff(template, self.now()))
                    self.tick(1200)
                    moved = self.player.position_at(self.now())[0]-PLAYER[0]
                    self.assertEqual(moved < 100, stops, moved)

    def test_pikachu_leaves_two_marks_and_pea_restores_energy(self):
        self.lend(47, 40)
        self.assertTrue(self.press()); self.tick(800)
        self.assertTrue(self.hits)
        self.assertTrue(self.target.has_buff(321122, self.now()))
        self.lend(33, 100)
        self.player.mp = 0
        self.assertTrue(self.press(PLAYER[0]+100))
        with patch.object(self.player, '_resource', wraps=self.player._resource) as gain:
            for _ in range(40):
                self.stand(100); self.tick(100)
        self.assertTrue(self.hits)
        self.assertIn(25, [c.args[0] for c in gain.call_args_list])

    def test_son_tinh_pellets_share_one_hit(self):
        self.lend(51)
        self.assertTrue(self.press())
        self.tick(500); self.stand(90); self.hits.clear()
        self.basic()
        self.assertEqual([h[1:] for h in self.hits], [('energy', True)])

    def test_no_vamp_rage_or_shield_from_passives(self):
        self.lend(57, 100)
        self.player.hp = D(500)
        self.assertTrue(self.press(PLAYER[0]+100, self.target.id))
        with patch.object(self.player, 'restore_hp', wraps=self.player.restore_hp) as heal:
            self.tick(1500)
        self.assertTrue(self.hits)
        self.assertFalse([c for c in heal.call_args_list if c.args[0] > 0])
        self.lend(62, 100)
        self.assertTrue(self.press(PLAYER[0]+100))
        with patch.object(self.player, '_resource', wraps=self.player._resource) as gain:
            self.tick(1500)
        self.assertTrue(self.hits)
        self.assertNotIn(20, [c.args[0] for c in gain.call_args_list])
        self.lend(8)
        self.assertTrue(self.press())
        self.assertFalse(self.player.has_buff(303111, self.now()))

    def test_daredevil_costs_no_health(self):
        self.lend(115)
        self.player.hp = self.player.max_hp
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
        self.assertEqual(self.player.hp, self.player.max_hp)

    def test_ichigo_e_cannot_be_used_on_himself(self):
        self.lend(64)
        self.player.mp = 150
        self.assertFalse(self.press(PLAYER[0], self.player.id))
        self.assertFalse(self.view._session['used'])
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
        from bangbang.gameplay.tanks.songoku import SongokuActions
        self.lend(42)
        self.assertIsNone(SongokuActions._teleport_target(self.view, self.player.id, PLAYER, self.now()))

    def test_dash_and_a_new_water_wall(self):
        for number, passes in ((67, True), (94, False)):
            with self.subTest(number=number):
                self.extra = (10000079,)
                self.lend(number, 900)
                keeper = next(a for a in self.arena.actors.values() if a.info.get('tank_id') == 10000079)
                keeper.position, keeper.motion = (PLAYER[0]+500, PLAYER[1]-400), None
                self.assertTrue(self.press())
                for _ in range(50):
                    if self.player.motion: break
                    self.tick(20)
                planned = self.player.motion[1]
                self.tick(20)
                x = round(self.player.position_at(self.now())[0])+110
                keeper._create_wall((x-200, PLAYER[1]), (x, PLAYER[1]), D(0), self.now())
                self.assertEqual(self.player.motion[1] == planned, passes)
                landed = False
                for _ in range(75):
                    self.tick(20)
                    landed = landed or self.player.has_buff(387203, self.now())
                if passes: self.assertEqual(self.player.position_at(self.now()), planned)
                else: self.assertTrue(landed)


class DonorFormTest(BorrowedBase):
    """The copy keeps the form the opponent was in, and only its E."""

    def lend(self, number, form, distance=150):
        self.donor = 10000000+number
        self.setUp()
        form(self.target)
        self.view = self.copy()
        self.target.max_hp = self.target.hp = D(10**7)
        self.stand(distance)
        self.hits.clear()

    def set(self, **state):
        return lambda actor: vars(actor).update(state)

    def ratio(self, key='iEgAtk'):
        power = self.player.combat_stat(key, self.now())
        return [raw/power for raw, _, _ in self.hits]

    def test_every_form_lends_its_own_button(self):
        def flame(actor): actor._buff(365405, self.now())
        cases = ((84, self.set(weather=0), 358501), (84, self.set(weather=1), 358201), (84, self.set(weather=2), 358801),
                 (92, self.set(melee=False), 367201), (92, self.set(melee=True), 367601),
                 (90, self.set(), 365201), (90, flame, 365501),
                 (82, self.set(), 356201), (82, self.set(form=dict(landed=False)), 356201),
                 (82, self.set(form=dict(landed=True, was_untargetable=False, was_immune=False)), 356221),
                 (61, self.set(fallen=False), 336201), (61, self.set(fallen=True), 336601))
        for number, form, skill in cases:
            with self.subTest(number=number, skill=skill):
                self.lend(number, form)
                self.assertEqual((self.slot(), self.view._session['base_skill']), (skill, skill))

    def test_the_form_is_fixed_when_copied_and_survives_a_restart(self):
        from bangbang.persistence.battle_persistence import dump_arena, restore_arena
        self.lend(92, self.set(melee=True))
        self.target.melee = False
        self.assertEqual(self.slot(), 367601)
        del self.player.damage
        restored = restore_arena(self.arena.state, dump_arena(self.arena), clock=self.clock)
        self.assertEqual(struct.unpack_from('<I', restored.player._cooldown(1)[1])[0], 367601)
        for name in ('melee', 'fallen', 'weather'): self.assertFalse(hasattr(self.player, name))

    def test_zhuge_thunder(self):
        self.lend(84, self.set(weather=1))
        power = self.player.combat_stat('iEgAtk', self.now())
        self.assertTrue(self.press(PLAYER[0]+150))
        self.tick(500)
        self.assertEqual([raw for raw, _, _ in self.hits], [power*D('1.81')])
        self.assertTrue(self.target.has_buff(358204, self.now()))
        self.assertEqual(self.player.combat_stat('iEgAtk', self.now()), power*D('1.05'), 'E raises attack by 5%')

    def test_zhuge_fog_stops_one_enemy_skill(self):
        self.lend(84, self.set(weather=2))
        self.assertTrue(self.press())
        self.assertTrue(self.player.has_buff(358921, self.now()))
        self.player.hp = D(1000); energy = self.player.mp
        self.arena.damage_context = (self.target.id, self.target.generation, 1, 1)
        self.target.damage(D(300), self.now(), target=self.player)
        self.assertEqual(self.player.hp, 1000)
        self.arena.damage_context = None
        self.tick(100)
        self.assertEqual(self.ratio(), [D('1.17')])
        self.assertTrue(self.target.has_buff(358922, self.now()))
        self.assertGreaterEqual(self.player.mp-energy, 30)
        self.tick(2500)
        self.assertGreater(self.player.hp, 1000)
        hp = self.player.hp
        self.target.damage(D(300), self.now(), target=self.player)
        self.assertLess(self.player.hp, hp, 'only one skill is stopped')
        self.tick(3000)
        self.assertEqual(self.player.borrow_sessions, {})

    def test_hades_harvester_circle_without_his_basic_bonus(self):
        self.lend(92, self.set(melee=True))
        interval = self.player.fire_interval(self.now())
        self.target.position = (PLAYER[0]-150, PLAYER[1])  # A full circle, not a cone.
        self.assertTrue(self.press())
        self.assertEqual(self.ratio(), [D('1.67')])
        self.assertEqual(self.player.fire_interval(self.now()), interval)

    def test_natsu_flame_dragon_heals_and_silences(self):
        self.lend(90, lambda actor: actor._buff(365405, self.now()), 500)
        self.player.hp = D(500)
        self.assertTrue(self.press())
        self.tick(200)
        self.assertEqual(self.ratio(), [D('1.66')])
        self.assertGreater(self.player.hp, 500)
        self.assertTrue(self.target.has_buff(365503, self.now()))

    def test_nezha_throws_three_rings_and_keeps_his_body(self):
        self.lend(82, self.set(form=dict(landed=True, was_untargetable=False, was_immune=False)), 300)
        max_hp = self.player.max_hp
        with patch.object(type(self.view), 'shoot', autospec=True, side_effect=type(self.view).shoot) as shoot:
            self.assertTrue(self.press())
            self.tick(60)
        self.assertEqual([c.args[1] for c in shoot.call_args_list], [356221]*3)
        self.assertEqual(self.slot(), 356211, 'the follow-up dash')
        self.tick(4000)
        self.assertEqual(self.ratio('iAttack')[0], D('2.12'))
        self.assertEqual((self.player.max_hp, self.slot()), (max_hp, COPY))

    def test_angel_fallen_pulls_without_the_forms_bonus(self):
        self.lend(61, self.set(fallen=True), 300)
        self.assertTrue(self.press())
        self.tick(550)
        self.assertEqual(self.ratio('iAttack'), [D('1.95')])
        self.assertLess(self.target.position[0]-PLAYER[0], 100)


class EveryTankCopyTest(unittest.TestCase):
    def test_copy_use_and_tick(self):
        for tank, cls in sorted(tank_action_classes().items()):
            if tank == KAKASHI: continue
            with self.subTest(tank=tank, name=cls.__name__):
                case = type('Case', (BorrowedBase,), dict(donor=tank, runTest=lambda self: None))()
                case.setUp()
                try:
                    if not getattr(cls, 'BORROWABLE_E', True): continue
                    view = case.copy()
                    self.assertEqual(case.slot(), view._session['base_skill'])
                    # Shields and heals take an ally: Kakashi himself here.
                    self.assertTrue(case.press(PLAYER[0]+150, case.target.id) or case.press(PLAYER[0], case.player.id),
                                    'the copied E did not cast')
                    for step in range(50):
                        case.tick(100)
                        if step in (6, 12) and case.player.borrowed is not None:
                            case.press(PLAYER[0]+150, case.target.id)
                        if step in (4, 9, 20): case.press(PLAYER[0]+150, slot=0)
                finally: case.doCleanups()


if __name__ == '__main__':
    unittest.main()
