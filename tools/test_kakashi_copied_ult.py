"""Kakashi's copied R and ultimate: channel, costs, cooldowns, giving up, death, reconnect.

Whether each donor's skill does the same in Kakashi's hands is checked by
tools.test_kakashi_copy_parity. Run from the project root:
    python -m unittest tools.test_kakashi_copied_ult -v
"""
import struct
import unittest
from unittest.mock import patch

from tools.test_kakashi_borrowed_e import PLAYER, BorrowedBase
from bangbang.engine.battle_runtime import tank_action_classes
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.borrowing import borrowed_e_rules
from bangbang.gameplay.tanks.borrowing.borrowed_e import KILL_RESET, executor
from bangbang.persistence import battle_persistence

MARK, HOLD, STUN, SILENCE = 330211, 330212, 330145, 314303


class CopyBase(BorrowedBase):
    def setUp(self):
        super().setUp()
        self.player.mp = 150

    def option(self, value, target=0, x=PLAYER[0]+400):
        return self.arena.handle_for(self.player.id, 503,
            struct.pack('<IIBhhB', self.arena.scene_id, target, 1, x, PLAYER[1], value))

    def channel(self, target=None):
        with patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
            return self.option(2, (target or self.target).id)

    def advance(self, ms, step=20):
        with patch('bangbang.ai.legacy_policy.team_visible', return_value=True):
            for _ in range(ms//step): self.tick(step)

    def copy_ult(self):
        self.player.cooldowns[1] = 0
        with patch.object(type(self.target), 'is_untargetable', return_value=False):
            self.assertTrue(self.channel())
            self.advance(1500)
        self.assertIsNotNone(self.player.borrowed)
        self.uses(self.lent)
        self.copied_at = self.now()
        self.advance(320)
        self.stand(150)
        return executor(self.player, self.player.borrowed)

    def left(self):
        return self.player.cooldowns[1] - self.now()

    def layers(self, actor, template):
        return actor.buff_stacks.get(template, 0) if actor.has_buff(template, self.now()) else 0


class ChannelTest(CopyBase):
    def test_marks_grow_and_kakashi_walks_at_half_speed_without_shooting(self):
        self.assertTrue(self.channel()); self.advance(20)
        speed = self.player._speed(self.now())
        self.assertEqual(self.layers(self.target, MARK), 1)
        self.assertTrue(self.player.blocked('attack', self.now()))
        self.advance(500); self.assertEqual(self.layers(self.target, MARK), 2)
        self.advance(500); self.assertEqual(self.layers(self.target, MARK), 3)
        self.advance(440); self.assertIsNone(self.player.borrowed)
        self.advance(40)
        self.assertEqual(self.layers(self.target, MARK), 0)
        self.assertEqual(self.layers(self.player, HOLD), 3)
        self.assertEqual(self.player._speed(self.now()), 2*speed)
        self.assertFalse(self.player.blocked('attack', self.now()))
        self.assertGreaterEqual(self.player.mp, 150, 'copying is free')

    def broken(self, act):
        self.assertTrue(self.channel()); self.advance(700)
        act(); self.advance(100)
        self.assertIsNone(self.player.copying)
        self.assertIsNone(self.player.borrowed)
        self.assertEqual(self.player.blinks, [])
        self.assertEqual(self.layers(self.target, MARK), 0)
        self.assertTrue(4800 <= self.left() <= 5000, self.left())
        self.advance(1500)
        self.assertIsNone(self.player.borrowed)

    def test_stun_breaks(self):
        self.broken(lambda: self.target._buff(STUN, self.now(), self.player.id, duration=300))

    def test_silence_breaks(self):
        self.broken(lambda: self.target._buff(SILENCE, self.now(), self.player.id, duration=300))

    def test_leaving_range_breaks(self):
        self.broken(lambda: self.stand(700))

    def test_knockback_breaks(self):
        def push():
            now = self.now(); at = self.player.position_at(now)
            self.player._set_motion(at, (at[0]+60, at[1]), 300, now, 1)
            self.player.forced_until = now+200
        self.broken(push)

    def test_target_death_breaks(self):
        self.broken(lambda: self.target.commit_hp(D(0), self.now()))

    def test_out_of_range_or_on_cooldown_does_not_start(self):
        self.stand(700); self.assertFalse(self.channel())
        self.stand(150); self.player.cooldowns[1] = self.now()+1000
        self.assertFalse(self.channel())

    def test_channel_is_refused_while_a_copy_is_held(self):
        self.copy(); self.assertFalse(self.channel())

    def test_death_during_the_channel_clears_the_mark(self):
        self.channel(); self.advance(600)
        self.player.passive_ready_at = 2**60  # No wooden stand-in this time.
        self.player.commit_hp(D(0), self.now()); self.advance(200)
        self.assertEqual(self.layers(self.target, MARK), 0)
        self.assertIsNone(self.player.copying)

    def test_checkpoint_in_the_middle_of_the_channel(self):
        self.channel(); self.advance(700); self.restore()
        self.assertEqual(self.layers(self.target, MARK), 2)
        self.advance(800)
        self.assertEqual(self.player.borrow_sessions[self.player.borrowed]['slot'], 2)

    def restore(self):
        self.player.__dict__.pop('damage', None)
        saved = battle_persistence.dump_arena(self.arena)
        self.arena = battle_persistence.restore_arena(self.arena.state, saved, self.clock)
        self.player, self.target = self.arena.player, self.arena.bot


class CopyRulesTest(CopyBase):
    donor = 10000050

    def native(self, view):
        from bangbang.persistence.template_repo import table_row
        return int(table_row('SkillTemplate_table.xml', nId=view._session['base_skill'])['iCoolTime'])

    def test_first_cast_costs_100_and_half_the_cooldown_waits_for_it(self):
        view = self.copy_ult(); total = view._session['cooldown']
        self.assertEqual(total, self.player.skill_cooldown(self.native(view), 1))
        self.player.mp = 99; self.assertFalse(self.press(PLAYER[0]+150))
        self.player.mp = 150; self.advance(19000-320)
        self.player.mp = 150
        self.assertTrue(self.press(PLAYER[0]+150))
        self.assertEqual(self.player.mp, 50)
        self.assertEqual(self.left(), max(total-19000, total//2))
        self.assertEqual(self.layers(self.player, HOLD), 0)

    def test_copied_cooldown_matches_donors_with_custom_timers(self):
        for tank, ms in ((42, 16000), (44, 36000), (46, 25000), (67, 20000)):
            with self.subTest(tank=tank):
                self.donor = 10000000 + tank
                self.setUp()
                view = self.copy_ult()
                self.assertEqual(view._session['cooldown'], self.player.skill_cooldown(ms, 1))

    def test_unused_ultimate_dropped(self):
        view = self.copy_ult(); total = view._session['cooldown']
        self.assertTrue(self.option(1))
        self.assertEqual(self.left(), min(10000, max(total//2, total-320)))
        self.assertEqual(self.layers(self.player, HOLD), 0)
        self.assertIsNone(self.player.borrowed)

    def test_dropping_never_lengthens_a_short_cooldown(self):
        view = self.copy_ult(); view._session['cooldown'] = 8000
        self.player.cooldowns[1] = self.now()+1000
        self.option(1); self.assertEqual(self.left(), 4000, 'half of an ultimate waits for its use')

    def test_an_unused_ultimate_is_held_for_ever(self):
        view = self.copy_ult(); total = view._session['cooldown']
        self.advance(180000, 500); self.assertIsNotNone(self.player.borrowed)
        self.assertEqual(self.layers(self.player, HOLD), 3)
        self.player.mp = 150; self.assertTrue(self.press(PLAYER[0]+150))
        self.assertEqual(self.left(), total//2)

    def test_unused_e_dropped(self):
        self.copy(); self.assertEqual(self.layers(self.player, HOLD), 1)
        self.option(1); self.assertEqual(self.left(), 5000)
        self.copy(); self.player.cooldowns[1] = self.now()+1200
        self.option(1); self.assertEqual(self.left(), 1200)

    def test_tap_copies_the_last_of_e_and_r(self):
        self.assertEqual(self.copy()._session['slot'], 1)
        self.option(1); self.target.last_skill = 10
        self.assertEqual(self.copy()._session['slot'], 10)
        self.option(1); tank = self.target.info['tank_id']
        with patch('bangbang.gameplay.tanks.borrowing.kakashi_borrowing.NO_R', frozenset((tank,))):
            self.assertEqual(self.copy()._session['slot'], 1)

    def test_death_drops_everything(self):
        self.copy_ult(); self.press(PLAYER[0]+150); self.advance(100)
        self.player.prevent_lethal_hit = lambda *a: None
        self.player.passive_ready_at = 2**60
        self.player.commit_hp(D(0), self.now()); self.advance(100)
        self.assertFalse(self.player.alive)
        self.assertIsNone(self.player.borrowed)

    def test_checkpoint_while_holding(self):
        self.copy_ult(); skill = self.slot(); ChannelTest.restore(self)
        self.assertEqual(self.slot(), skill)
        self.assertEqual(self.layers(self.player, HOLD), 3)
        self.player.mp = 150
        self.assertTrue(self.press(PLAYER[0]+150))


class AllyTest(CopyBase):
    def setUp(self):
        super().setUp()
        self.target.camp = self.player.camp

    def test_an_ally_can_be_copied(self):
        self.copy_ult()
        self.assertEqual(self.player.borrow_sessions[self.player.borrowed]['slot'], 2)


class ResumeTest(CopyBase):
    donor = 10000001  # Iron Man's long beam.

    def test_reconnect_in_a_running_ultimate_shows_the_hold_mark_once(self):
        self.copy_ult(); self.press(PLAYER[0]+150); self.advance(1600)
        self.assertIsNotNone(self.player.borrowed)
        ChannelTest.restore(self)
        self.assertEqual(self.slot(), 363601)
        packets = battle_persistence.resume_packets(self.arena)
        marks = [struct.unpack('<IIIBII', body) for code, body in packets if code == 1558 and struct.unpack_from('<I', body, 4)[0] == HOLD]
        self.assertEqual([row[3] for row in marks], [3])
        self.assertIn((1559, struct.pack('<II', self.player.id, marks[0][2])), packets)
        self.advance(12000); self.assertIsNone(self.player.borrowed)
        self.assertFalse(self.player.blocked('attack', self.now()))

    def test_later_steps_are_free(self):
        self.copy_ult()
        self.assertEqual(len(self.player.blinks), 1)
        self.player.mp = 99
        self.assertFalse(self.press(PLAYER[0]+150))
        self.assertEqual(len(self.player.blinks), 1)
        self.player.mp = 100
        self.assertTrue(self.press(PLAYER[0]+150))
        self.assertEqual(len(self.player.blinks), 2)
        self.advance(1600)
        mp = self.player.mp = 0
        self.assertTrue(self.press(PLAYER[0]+150))
        self.assertEqual(self.player.mp, mp)
        self.assertEqual(len(self.player.blinks), 2)


class KillResetTest(CopyBase):
    def test_kills_make_the_button_ready(self):
        for tank in sorted(KILL_RESET):
            with self.subTest(tank=tank):
                self.donor = tank; self.setUp()
                self.copy_ult()
                self.target.block_hit = lambda *a, **k: (False, [])  # Pegasus wards off one skill.
                self.target.hp = D(1); self.player.stats = dict(self.player.stats, iAttack='900', iEgAtk='900')
                self.assertTrue(self.press(PLAYER[0]+150, self.target.id))
                for _ in range(40):
                    self.advance(100)
                    if not self.target.alive: break
                    self.stand(60); self.target.hp = D(1)
                    self.press(PLAYER[0]+60, self.target.id)
                self.assertFalse(self.target.alive)
                self.assertLessEqual(self.left(), 1500)


class SharedEffectsTest(CopyBase):
    def start(self, n, slot=2, extra=()):
        self.donor, self.extra = 10000000+n, extra
        super().setUp()
        self.enterContext(patch('bangbang.ai.legacy_policy.team_visible', return_value=True))
        self.enterContext(patch('bangbang.engine.battle_runtime.TankActions.combat_stat',
                                lambda actor, key, now: D(1000)))
        self.target.last_skill = slot
        return self.copy_ult() if slot == 2 else self.copy()

    def setUp(self):
        pass  # Each case chooses the donor before creating its arena.

    def shoot(self):
        self.assertTrue(self.press(PLAYER[0]+150, self.target.id))

    def basic(self):
        from bangbang.engine.battle_runtime import TankActions
        hits = []
        original = TankActions.damage
        def record(actor, raw, now, **kw):
            if actor is self.player and kw.get('target') is self.target and kw.get('basic'):
                hits.append((raw, kw.get('school')))
            return original(actor, raw, now, **kw)
        with patch.object(TankActions, 'damage', record):
            self.assertTrue(self.press(PLAYER[0]+150, slot=0, auto=True))
            self.advance(400)
        return hits

    def test_pegasus_assist_within_five_seconds_only(self):
        for delay in (1500, 6000):
            with self.subTest(delay=delay):
                view = self.start(35, extra=(10000019,10000019))
                self.arena.actors[3].camp = self.player.camp
                # Hit a separate tank without Pegasus's passive spell shield.
                self.target = self.arena.actors[4]
                self.target.hp = self.target.max_hp = D(10**7)
                self.stand(150)
                self.shoot()
                self.advance(delay)
                self.assertTrue(view.assists)
                self.target.hp = D(1)
                self.arena.actors[3].damage(1000, self.now(), target=self.target)
                self.assertFalse(self.target.alive)
                self.assertEqual(self.left(), 1500 if delay==1500 else view._session['cooldown']-320-delay)
                self.advance(5200, 100)
                self.assertFalse(self.player.borrow_sessions)

    def test_naruto_can_accelerate_once_after_hitting_two(self):
        view = self.start(44, extra=(10000019,))
        other = self.arena.actors[3]
        other.position, other.motion = self.target.position, None
        other.max_hp = other.hp = D(10**7)
        self.shoot()
        self.advance(1200)
        self.assertIsNotNone(view.vortex_recast(self.now()))
        self.assertEqual(self.player.borrowed, view._session['serial'])
        self.assertEqual(struct.unpack_from('<IBb', self.player._cooldown(1)[1]), (318301, 1, 1))
        self.player.mp = 0
        self.shoot()
        self.assertIsNone(view.vortex_recast(self.now()))
        self.assertIsNone(self.player.borrowed)
        self.assertEqual(self.player.mp, 0)
        self.assertEqual(self.basic(), [(1500, 'energy')])

    def test_assassin_bonus_is_one_energy_hit_and_stuns(self):
        self.start(48, 10)
        self.shoot()
        self.advance(1100)
        self.assertEqual(self.basic(), [(1250, 'energy')])
        self.assertTrue(self.target.has_buff(322431, self.now()))

    def test_daredevil_basic_against_own_mark(self):
        self.start(115, 10, extra=(10000019,))
        # The donor can dodge ordinary shots. Use a stationary second opponent.
        self.target.position = (PLAYER[0], PLAYER[1]+300)
        self.target = self.arena.actors[3]
        self.target.hp = self.target.max_hp = D(10**7)
        self.stand(150)
        self.shoot()
        self.advance(1000)
        self.assertTrue(self.target.has_buff(391413, self.now()))
        self.assertEqual(self.basic(), [(1250, 'energy')])

    def test_sasuke_attacking_breaks_stealth_and_arms_ward(self):
        view = self.start(93, 10)
        self.shoot()
        self.advance(100)
        self.target.damage(300, self.now(), target=self.player, basic=True)
        self.assertTrue(self.player.has_buff(368403, self.now()))
        self.basic()
        self.assertFalse(self.player.has_buff(368403, self.now()))
        self.assertEqual(view.ward_count, 3)

    def test_zoro_reflects_once_and_uses_mouse_reply(self):
        view = self.start(77, 10)
        self.shoot()
        self.assertFalse(self.player.reflect_projectile({'reflected':True}, self.now()))
        front = {'id':99, 'start':(PLAYER[0]+150, PLAYER[1]), 'end':PLAYER, 'attack_key':(2,1,1,1)}
        back = {'id':100, 'start':(PLAYER[0]-150, PLAYER[1]), 'end':PLAYER, 'attack_key':(2,1,1,2)}
        self.assertTrue(view.parries(front, self.now()))
        self.assertFalse(view.parries(back, self.now()))
        self.assertTrue(self.player.reflect_projectile(front, self.now()))
        self.advance(20)
        self.assertEqual(len(view.reflections), 1)
        self.assertFalse(self.player.has_buff(351431, self.now()))
        payload = struct.pack('<Ihhhh', self.arena.scene_id, *PLAYER, PLAYER[0]+150, PLAYER[1])
        self.arena.handle_for(1, 510, payload)
        self.assertEqual(view.reflections, [])
        self.advance(500)
        self.assertEqual(self.hits, [(1440, 'physical', False)])
        self.assertFalse(self.player.has_buff(351431, self.now()))

    def test_lubu_r_needs_no_extra_chakra(self):
        self.start(75, 10)
        self.player.mp = 0
        self.shoot()
        self.advance(600)
        self.assertEqual(self.hits, [(1840, 'physical', False)])

    def test_swordgod_same_full_energy_snapshot(self):
        view = self.start(81)
        self.assertEqual(view.mp, 100)
        self.target.hp -= D(1000)
        self.shoot()
        self.advance(1600)
        self.assertEqual(self.hits, [(D('1237.5'), 'physical', False), (D('148.5'), 'true', False)])

    def test_zhao_drag_checks_hold_time_and_preserves_third_press(self):
        from bangbang.network.combat_codecs import COPY_LONG_SAT_PRESS, COPY_LONG_SAT_DRAG
        from bangbang.network.ws_bridge import NativeGuard
        view = self.start(67)
        for flag in (COPY_LONG_SAT_PRESS, COPY_LONG_SAT_DRAG):
            packet = struct.pack('<IIBhhB', self.arena.scene_id, 0, 1, *PLAYER, flag)
            NativeGuard._validate_m4(None, 503, packet)
            with self.assertRaises(ValueError):
                NativeGuard._validate_m4(None, 503, packet[:-1]+b'\x06')
        self.shoot()
        self.advance(300)
        self.player.mp = 0
        self.option(COPY_LONG_SAT_DRAG)
        self.assertFalse(view.dash)
        self.option(COPY_LONG_SAT_PRESS)
        self.advance(240)
        self.option(COPY_LONG_SAT_DRAG)
        self.assertIn('dragged', view.dash)
        self.advance(650)
        self.assertEqual(view.space_recast['stage'], 3)
        self.shoot()
        self.assertFalse(view.space_recast)

    def test_input_rejects_stale_executor(self):
        view = self.start(1)
        self.assertTrue(self.arena.input_open(self.now(), view))
        self.option(1)
        self.advance(100)
        self.assertFalse(self.arena.input_open(self.now(), view))

    def test_falcon_radar_clears_a_copied_sniper_mine(self):
        view = self.start(101, 10, extra=(10000104,))
        radar = self.arena.actors[3]
        radar.position, radar.motion = (PLAYER[0]+350, PLAYER[1]), None
        self.stand(350)
        self.shoot()
        self.advance(600)
        ident, = view.traps
        self.assertFalse(view.traps[ident].get('triggered'))
        radar._radar({'pos':radar.position},self.now())
        self.assertIn(ident,view.traps)
        radar._radar({'pos':PLAYER},self.now())
        self.assertNotIn(ident,self.arena.objects)
        self.assertFalse(view.traps)
        self.advance(500)
        self.assertFalse(self.hits)


class GiveUpTest(CopyBase):
    def body(self):
        now, p = self.now(), self.player
        return dict(speed=p._speed(now), blocked=p.blocked('attack', now), untargetable=p.is_untargetable(),
                    area=p.is_area_targetable(), cc=p.cc_immune(now), immune=p.damage_immune('physical', now),
                    energy=p.damage_immune('energy', now), max_hp=p.max_hp, interval=p.fire_interval(now),
                    basic=self.slot(0), attack=p.combat_stat('iAttack', now))

    def undo_enemy(self):
        # Slows of the opponent's own passives are no trace of the copy.
        for owner, template in list(self.arena.active_buffs):
            if owner == self.player.id and self.player.buff_sources.get(template) != owner:
                self.player.remove_buff(template, self.now())

    def test_every_ultimate_can_be_given_up_at_any_moment(self):
        for tank in sorted(t for t in tank_action_classes() if t != 10000055):
            if tank in borrowed_e_rules.NO_ULT: continue
            for wait in (60, 300, 900, 2000, 4000):
                with self.subTest(tank=tank, wait=wait):
                    self.donor = tank; self.extra = ()
                    self.setUp()
                    if tank == 10000073: self.target.camp = self.player.camp  # Linked to an ally only.
                    self.player.passive_ready_at = 2**60
                    self.player.max_hp = self.player.hp = D(10**6)
                    self.copy_ult(); self.advance(400)
                    self.player.remove_buff(330122, self.now())
                    self.player.blinks, self.player.shocks = [], 0
                    before = self.body()
                    self.player.mp = 150
                    self.assertTrue(self.press(PLAYER[0]+150, self.target.id) or
                                    self.press(PLAYER[0]+150, self.player.id))
                    self.advance(wait)
                    if self.player.borrowed is None: continue  # Already over.
                    left = self.left()
                    self.assertTrue(self.option(1))
                    self.assertAlmostEqual(self.left(), max(0, round(left*.3)), delta=1)
                    self.assertIsNone(self.player.borrowed)
                    self.advance(700)  # Longest stop after a blink or a knockback.
                    self.player.blinks, self.player.shocks = [], 0
                    self.player.remove_buff(330122, self.now())
                    self.undo_enemy(); self.assertEqual(self.body(), before)
                    self.assertTrue(self.player.alive)
                    for _ in range(40):  # The last scheduled step of the ultimate forgets the copy.
                        if not self.player.borrow_sessions: break
                        self.advance(500, 100)
                    self.assertEqual(self.player.borrow_sessions, {})

    def test_every_ultimate_survives_a_reconnect(self):
        for tank in sorted(t for t in tank_action_classes() if t != 10000055):
            with self.subTest(tank=tank):
                self.donor = tank; self.setUp()
                if tank == 10000073: self.target.camp = self.player.camp
                self.player.passive_ready_at = 2**60
                self.player.max_hp = self.player.hp = D(10**6)
                view = self.copy_ult()
                # Compare donor effects separately from Kakashi's own charge rewards.
                self.player.blinks, self.player.shocks = [], 0
                before = self.body()
                # Two runs of the same moment, one of them through a checkpoint.
                self.assertTrue(self.press(PLAYER[0]+150, self.target.id) or
                                self.press(PLAYER[0]+150, self.player.id))
                self.advance(300)
                # Mikasa's instant slash at 150px misses and is over before the checkpoint.
                before_sessions={k:s['tank'] for k,s in self.player.borrow_sessions.items()}
                if tank==10000078:
                    self.assertEqual(before_sessions,{})
                    self.assertIsNone(self.player.borrowed)
                else:
                    self.assertEqual(before_sessions,{1:view._session['tank']})
                ChannelTest.restore(self)
                self.assertTrue(battle_persistence.resume_packets(self.arena))
                self.assertEqual({k:s['tank'] for k,s in self.player.borrow_sessions.items()},before_sessions)
                if not before_sessions:self.assertIsNone(self.player.borrowed)
                self.advance(3000)
                if self.player.borrowed is not None: self.option(1)
                for _ in range(40):
                    if not self.player.borrow_sessions: break
                    self.advance(500, 100)
                self.assertEqual(self.player.borrow_sessions, {})
                self.undo_enemy(); self.player.blinks, self.player.shocks = [], 0
                self.player.remove_buff(330122, self.now())
                self.assertEqual(self.body(), before)


class BotTest(CopyBase):
    donor = 10000050

    def bot_copies(self, slot):
        from bangbang.ai.legacy.tanks import bot_ai19
        self.target.last_skill = slot
        view = self.copy()
        self.assertEqual(view._session['slot'], slot)
        now = self.now(); pos = self.target.position_at(now)
        seen = [dict(id=self.target.id, pos=pos, hp=1, max_hp=1, velocity=(0, 0),
                     **bot_ai19.observation(self.player, self.target, now))]
        return bot_ai19, bot_ai19.borrowed_choices(self.player, {}, seen[0], seen, pos, False, False, now)

    def test_a_bot_presses_e_for_a_copied_r(self):
        for donor in (10000003, 10000019, 10000056, 10000050, 10000041, 10000109):
            with self.subTest(donor=donor):
                self.donor = donor; self.setUp()
                _, choices = self.bot_copies(10)
                self.assertTrue(all(choice[0] == 1 for choice in choices))

    def test_every_bot_policy_accepts_a_copied_r(self):
        for donor in sorted(set(tank_action_classes())-borrowed_e_rules.NO_R-{10000055}):
            with self.subTest(donor=donor):
                self.donor = donor; self.setUp(); self.bot_copies(10)


if __name__ == '__main__':
    unittest.main()
