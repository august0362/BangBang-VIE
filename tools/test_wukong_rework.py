"""Wukong mini-rework: Linh Hau points, staff tip, armor break, clone window, execute ultimate.

Run from the project root:  python -m unittest tools.test_wukong_rework -v
"""
import json
import math
import random
import struct
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.engine.battle_runtime import BattleArena, TankActions
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks import wukong
from bangbang.persistence.template_repo import table_row

PLAYER = (500, 540)


class WukongBase(unittest.TestCase):
    tank_id = 10000036
    bot_tank = 10000019

    def setUp(self):
        self.clock = VirtualClock()
        state = dict(char_id=555, name='Tester', tank_id=self.tank_id, tank_level=1,
                     room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
                     battle=dict(scene_id=589), bots=[dict(object_id=2, acct_id=1234,
                         tank_id=self.bot_tank, tank_level=1, name='Opponent', side='enemies')])
        self.arena = BattleArena(state, clock=self.clock, rng=random.Random(42))
        self.tick(3100)
        self.player = self.arena.player
        self.player.position = PLAYER
        self.target = self.arena.bot
        self.target.position = (600, 540)
        map_tick = patch('bangbang.gameplay.maps.map_objects.tick', return_value=[])
        map_tick.start()  # Isolate measured damage from the map's automated turrets.
        self.addCleanup(map_tick.stop)

    def now(self):
        return self.clock()

    def tick(self, ms):
        return self.arena.tick(self.clock.advance(ms))

    def cast(self, slot, x, y=540):
        request = struct.pack('<IIBhh', self.arena.scene_id, 0, slot, x, y)
        return self.arena.handle_for(self.player.id, 503, request)

    def add_enemy(self, ident, position):
        other = type(self.target)(self.arena, ident, dict(self.target.info, object_id=ident, acct_id=1234 + ident),
                                  self.target.camp, position)
        self.arena.actors[other.id] = other
        return other


class WukongReworkTest(WukongBase):
    def setUp(self):
        super().setUp()
        self.assertIsInstance(self.player, wukong.WukongActions)

    # ---------- helpers ----------
    def empower(self):
        self.player._empower(self.now())

    def sweep(self, x=700, y=540):
        """Empowered basic toward (x, y); resolves its 10 ms hit."""
        self.empower()
        self.player.cooldowns[0] = 0
        self.player.position, self.player.motion = PLAYER, None
        packets = self.cast(0, x, y)
        return packets + self.tick(20)

    def spin(self):
        self.player.cooldowns[10] = 0
        self.player.position, self.player.motion = PLAYER, None
        packets = self.cast(10, 700)
        return packets + self.tick(120)

    def ult(self, x=760, y=540):
        self.player.cooldowns[2] = 0
        packets = self.cast(2, x, y)
        self.tick(720)
        return packets

    def dash(self, x=900, y=540):
        return self.cast(1, x, y)

    def clones(self):
        return [a for a in self.arena.actors.values() if isinstance(a, wukong.WukongClone) and a.alive]

    def slot1(self):
        skill, slot, count, end, _ = struct.unpack_from('<IBbQQ', self.player._cooldown(1)[1])
        return skill, end

    # ---------- Linh Hau ----------
    def test_empowered_sweep_that_misses_gives_nothing(self):
        self.target.position = (300, 540)            # Behind Wukong: outside the 180 degree sweep.
        self.sweep()
        self.assertEqual(self.player.linh_hau, 0)
        self.assertEqual(self.target.hp, self.target.max_hp)

    def test_normal_basic_and_dash_give_nothing(self):
        self.player.cooldowns[0] = 0
        self.cast(0, 700)
        self.tick(600)
        self.assertLess(self.target.hp, self.target.max_hp, 'the plain basic still hits')
        self.dash()
        self.tick(500)
        self.assertEqual(self.player.linh_hau, 0)

    def test_sweep_hitting_one_tank_gives_one(self):
        self.sweep()
        self.assertEqual(self.player.linh_hau, 1)

    def test_sweep_hitting_many_tanks_still_gives_one(self):
        self.add_enemy(50, (620, 500)); self.add_enemy(51, (620, 580))
        self.sweep()
        self.assertEqual(self.player.linh_hau, 1)

    def test_spin_hitting_many_tanks_still_gives_one(self):
        others = [self.add_enemy(50, (420, 540)), self.add_enemy(51, (500, 650))]
        self.spin()
        self.assertTrue(all(o.hp < o.max_hp for o in others + [self.target]))
        self.assertEqual(self.player.linh_hau, 1)

    def test_spin_that_misses_still_gives_one(self):
        self.target.position = (1200, 540)
        self.spin()
        self.assertEqual(self.target.hp, self.target.max_hp)
        self.assertEqual(self.player.linh_hau, 1)

    def test_rejected_spin_gives_nothing(self):
        self.player.cooldowns[10] = self.now() + 5000
        self.assertFalse(self.cast(10, 700))
        self.tick(200)
        self.assertEqual(self.player.linh_hau, 0)

    def test_ultimate_that_hits_nothing_still_gives_one(self):
        self.target.position = (1500, 540)
        self.assertTrue(self.ult())
        self.assertEqual(self.target.hp, self.target.max_hp)
        self.assertEqual(self.player.linh_hau, 1)

    def test_rejected_ultimate_gives_nothing(self):
        self.player.cooldowns[2] = self.now() + 5000       # On cooldown.
        self.assertFalse(self.cast(2, 700))
        self.player.cooldowns[2] = 0
        self.assertFalse(self.cast(2, *map(int, self.player.position_at(self.now()))))  # start == dest.
        self.tick(800)
        self.assertEqual(self.player.linh_hau, 0)

    def test_points_accumulate_past_5_10_100_without_cap(self):
        for expected in range(1, 101):
            self.spin()
            self.target.hp = self.target.max_hp     # Keep the dummy alive.
            if expected in (5, 10, 100):
                self.assertEqual(self.player.linh_hau, expected)
        self.assertEqual(self.player.linh_hau, 100)

    def test_hitting_a_clone_or_summon_gives_nothing(self):
        decoy = self.enemy_clone((620, 540))
        self.target.position = (1500, 540)
        self.sweep()
        self.assertLess(decoy.hp, decoy.max_hp, 'the decoy is hit...')
        self.assertEqual(self.player.linh_hau, 0, '...but it is not a real enemy tank')
        minion = self.add_enemy(60, (620, 560)); minion.info['npc_template'] = 1
        self.sweep()
        self.assertLess(minion.hp, minion.max_hp)
        self.assertEqual(self.player.linh_hau, 0)

    def enemy_clone(self, pos):
        info = dict(acct_id=99, tank_level=1, tank_id=10000036, npc_template=wukong.CLONE_NPC_TEMPLATE, owner=self.target.id,
                    source_generation=0, name='x', in_room=True, summon_stats=dict(self.player.stats),
                    summon_hp=str(self.player.max_hp))
        info['summon_stats']['iHp'] = str(self.player.max_hp)
        clone = wukong.WukongClone(self.arena, 77, info, self.target.camp, pos)
        self.arena.actors[77] = clone
        return clone

    @patch.object(wukong, 'CLIENT_TEMPLATES_READY', False)
    def test_gate_off_never_sends_unknown_templates(self):
        # A client without 310151/310251 blocks every cast if a tank carries a buff it does not know.
        packets = []
        self.player.linh_hau = 4
        packets += self.spin()
        packets += self.dash()
        sent = [struct.unpack_from('<II', b)[1] for c, b in packets if c == 1558]
        self.assertNotIn(wukong.LINH_HAU_BUFF, sent)
        props = [struct.unpack_from('<I', b)[0] for c, b in packets if c in (1572, 1579)]
        self.assertNotIn(wukong.CLONE_SKILL, props)
        self.assertIsNotNone(self.player.window)
        self.assertEqual(self.slot1(), (310201, self.player.window['ready_at']), 'E shows the dash icon, armed')

    def test_gate_on_only_with_templates_in_client_catalog(self):
        if not wukong.CLIENT_TEMPLATES_READY:
            self.skipTest('client gate is off')
        root = Path(__file__).resolve().parents[1] / 'assets' / 'html5'
        m6 = json.loads((root / 'm6_asset_catalog.json').read_text(encoding='utf-8'))
        m7 = json.loads((root / 'm7_robo_ui_catalog.json').read_text(encoding='utf-8'))
        self.assertIn(str(wukong.LINH_HAU_BUFF), m6['buffs'])
        self.assertIn(str(wukong.CLONE_SKILL), m6['skills'])
        self.assertIn(str(wukong.CLONE_SKILL), m7['skills'], 'E-slot icon')

    # ---------- display (client gate on) ----------
    def test_gate_on_shows_stacks_and_swaps_the_e_icon(self):
        with patch.object(wukong, 'CLIENT_TEMPLATES_READY', True):
            self.player.linh_hau = 4
            self.spin()
            self.assertEqual(self.player.buff_stacks[wukong.LINH_HAU_BUFF], 5)
            self.dash()
            self.tick(wukong.CLONE_INPUT_GUARD_MS)
            self.assertEqual(self.slot1(), (wukong.CLONE_SKILL, 0))
            self.cast(1, 900)
            self.assertNotIn(wukong.LINH_HAU_BUFF, {t for (o, t) in self.arena.active_buffs if o == self.player.id},
                             '0 points removes the stack buff')
            skill, end = self.slot1()
            self.assertEqual((skill, end), (310201, self.player.cooldowns[1]), 'back to E with its real cooldown')

    def test_stack_count_sent_to_client_is_clamped_to_255(self):
        with patch.object(wukong, 'CLIENT_TEMPLATES_READY', True):
            self.player.linh_hau = 300
            packets = self.spin()
            self.assertEqual(self.player.linh_hau, 301, 'the gameplay value is not capped')
            adds = [b for c, b in packets if c == 1558 and struct.unpack_from('<II', b)[1] == wukong.LINH_HAU_BUFF]
            self.assertTrue(adds)
            self.assertEqual(struct.unpack_from('<IIIB', adds[-1])[3], 255)
            self.assertEqual(self.player.buff_stacks[wukong.LINH_HAU_BUFF], 255)
            self.assertEqual(int(table_row('BuffTemplate_table.xml', nBuffId=wukong.LINH_HAU_BUFF)['iStackCount']), 255)
            from bangbang.persistence.battle_persistence import resume_packets
            resumed = [b for c, b in resume_packets(self.arena)
                       if c == 1558 and struct.unpack_from('<II', b)[1] == wukong.LINH_HAU_BUFF]
            self.assertEqual(struct.unpack_from('<IIIB', resumed[-1])[3], 255, 'reconnect resend is clamped too')

    # ---------- clone window ----------
    def test_dash_with_four_points_opens_nothing(self):
        self.player.linh_hau = 4
        self.dash()
        self.assertIsNone(self.player.window)
        self.assertEqual(self.slot1(), (310201, self.player.cooldowns[1]))

    def test_dash_with_five_points_opens_the_window(self):
        self.player.linh_hau = 5
        self.dash()
        self.assertIsNotNone(self.player.window)
        self.assertEqual(self.player.window['end'], self.now() + wukong.CLONE_WINDOW_MS)

    def test_fifth_point_during_cooldown_opens_the_window(self):
        self.player.linh_hau = 4
        self.dash()
        self.tick(600)
        self.assertIsNone(self.player.window)
        self.spin()
        self.assertEqual(self.player.linh_hau, 5)
        self.assertIsNotNone(self.player.window)

    def test_point_gained_after_dash_cooldown_does_not_open(self):
        self.player.linh_hau = 4
        self.spin()                                   # Dash ready: no window.
        self.assertEqual(self.player.linh_hau, 5)
        self.assertIsNone(self.player.window)

    def test_window_expires_without_cost_and_does_not_reopen_itself(self):
        self.player.linh_hau = 7
        self.dash()
        dash_end = self.player.cooldowns[1]
        self.tick(wukong.CLONE_WINDOW_MS + 10)
        self.assertIsNone(self.player.window)
        self.assertEqual(self.player.linh_hau, 7)
        self.assertEqual(self.player.cooldowns[1], dash_end)
        self.assertEqual(self.slot1(), (310201, dash_end), 'E shows its real remaining cooldown')
        self.tick(1000)
        self.assertIsNone(self.player.window, 'no automatic reopen while E is still cooling')
        self.assertFalse(self.clones())

    def test_window_outlives_a_finished_dash_cooldown(self):
        self.player.linh_hau = 5
        self.dash()
        self.player.cooldowns[1] = self.now() + 1000  # E finishes inside the window.
        self.tick(1500)
        self.assertIsNotNone(self.player.window)
        self.cast(1, 900)
        self.assertEqual(len(self.clones()), 1, 'the clone, not a dash')
        self.assertEqual(self.player.linh_hau, 0)
        self.assertEqual(self.slot1(), (310201, self.player.cooldowns[1]))
        self.assertLessEqual(self.player.cooldowns[1], self.now(), 'E is ready afterwards')
        self.tick(1)
        self.cast(1, 900)
        self.assertTrue(self.player.has_buff(310211, self.now()), 'then a normal dash')

    def test_clone_costs_exactly_five_and_keeps_dash_cooldown(self):
        self.player.linh_hau = 6
        self.dash()
        dash_end = self.player.cooldowns[1]
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.player.remove_buff(310204, self.now())
        shields_before = self.player.shields
        pos = self.player.position_at(self.now())
        self.cast(1, 900)
        self.assertEqual(self.player.linh_hau, 1)
        self.assertEqual(self.player.cooldowns[1], dash_end, 'the real dash cooldown is not reset or changed')
        self.assertIsNone(self.player.window, '1 point left: no new window')
        (clone,) = self.clones()
        self.assertEqual(clone.position_at(self.now()), pos, 'clone stays where it was cast')
        self.assertTrue(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, self.now()))
        self.assertFalse(self.player.has_buff(310204, self.now()), 'no reactive shield re-armed')
        self.assertEqual(self.player.shields, shields_before)

    def test_clone_cast_does_not_empower(self):
        self.player.linh_hau = 5
        self.dash()
        self.player.remove_buff(310111, self.now())
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        self.assertFalse(self.player.has_buff(310111, self.now()))

    def test_twelve_points_two_clones_leaves_two(self):
        self.player.linh_hau = 12
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        self.assertEqual(self.player.linh_hau, 7)
        self.assertIsNotNone(self.player.window, 'used, 7 left and E still cooling: a new window')
        self.cast(1, 900)
        self.assertEqual(self.player.linh_hau, 7, 'an immediate repeat is ignored')
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        self.assertEqual(self.player.linh_hau, 2)
        self.assertEqual(len(self.clones()), 2)
        self.assertIsNone(self.player.window)
        self.cast(1, 900)
        self.assertEqual(self.player.linh_hau, 2, 'not enough points: no cast')

    def test_not_enough_points_no_clone(self):
        self.player.linh_hau = 4
        self.dash()
        self.tick(400)
        self.assertFalse(self.cast(1, 900))
        self.assertEqual((self.player.linh_hau, self.clones()), (4, []))

    def test_extra_points_do_not_refresh_an_open_window(self):
        self.player.linh_hau = 5
        self.dash()
        end = self.player.window['end']
        self.tick(1000)
        self.spin()
        self.assertEqual(self.player.linh_hau, 6)
        self.assertEqual(self.player.window['end'], end)
        self.tick(end - self.now() + 1)
        self.assertIsNone(self.player.window)

    def test_point_after_expiry_reopens_once(self):
        self.player.linh_hau = 5
        self.dash()
        self.player.cooldowns[1] = self.now() + 20000  # Keep E cooling for this test.
        self.tick(wukong.CLONE_WINDOW_MS + 10)
        self.assertIsNone(self.player.window)
        self.spin()
        self.assertIsNotNone(self.player.window, 'a new point while E cools may reopen it')

    def test_duplicate_and_spam_packets_cast_once(self):
        self.player.linh_hau = 20
        self.dash(); self.dash()                      # Duplicate E packet in the same ms.
        self.assertEqual(self.player.linh_hau, 20, 'the duplicate dash packet does not fire the clone')
        self.assertFalse(self.clones())
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        for _ in range(5):
            self.cast(1, 900)                         # Spam in one ms.
        self.assertEqual(self.player.linh_hau, 15)
        self.assertEqual(len(self.clones()), 1)

    def _ready_clone(self):
        self.player.linh_hau = 5
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS + 200)  # dash finished
        return self.player.position_at(self.now())

    def test_clone_blinks_toward_cursor_and_stealth_lasts_2s(self):
        self.assertEqual(wukong.CLONE_STEALTH_MS, 2000)
        pos = self._ready_clone()
        objects = set(self.arena.actors)
        self.cast(1, pos[0] - 300, pos[1])
        (clone,) = self.clones()
        self.assertEqual(clone.position_at(self.now()), pos, 'clone stays at the start')
        landed = self.player.position_at(self.now())
        self.assertAlmostEqual(math.dist(pos, landed), wukong.CLONE_BLINK, delta=1.5)
        self.assertLess(landed[0], pos[0], 'blink goes toward the cursor')
        self.assertEqual(set(self.arena.actors) - objects, {clone.id}, 'no trail object')
        self.assertFalse(self.player.info.get('damage_immune'))
        self.tick(wukong.CLONE_STEALTH_MS - 1)
        self.assertTrue(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, self.now()))
        self.tick(2)
        self.assertFalse(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, self.now()))

    def test_clone_blink_uses_wall_clipped_blink(self):
        pos = self._ready_clone()
        with patch.object(type(self.player), 'blink_destination', autospec=True,
                          side_effect=lambda actor, start, dest: start) as blink:
            self.cast(1, pos[0] + 300)
        blink.assert_called_once()
        self.assertEqual(self.player.position_at(self.now()), pos, 'blocked blink keeps Wukong in place')
        self.assertEqual(len(self.clones()), 1)

    def test_stealth_and_clone_timers_are_independent(self):
        self.player.linh_hau = 5
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        self.tick(wukong.CLONE_STEALTH_MS + 1)
        self.assertFalse(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, self.now()))
        self.assertEqual(len(self.clones()), 1)
        self.tick(wukong.CLONE_LIFETIME_MS - wukong.CLONE_STEALTH_MS)
        self.assertFalse(self.clones())

    def test_stealth_is_not_damage_immunity_and_attacks_reveal(self):
        self.player.linh_hau = 5
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        now = self.now()
        self.assertFalse(self.player.is_untargetable())
        hp = self.player.hp
        self.target.damage(Decimal(200), now, target=self.player)
        self.assertLess(self.player.hp, hp, 'stealth does not grant immunity')
        self.assertTrue(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, now))
        self.player.cooldowns[0] = 0
        self.cast(0, 1200)
        self.assertFalse(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, self.now()), 'attacking reveals Wukong')

    def test_clone_deals_no_damage_and_can_be_hit(self):
        self.player.linh_hau = 5
        self.target.position = (1400, 540)
        self.dash(300)
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        (clone,) = self.clones()
        hp = self.target.hp
        self.tick(1000)
        self.assertEqual(self.target.hp, hp)
        self.assertFalse(clone.cast(0, (0, 0), (10, 0), 0, self.now()))
        self.target.damage(Decimal(100), self.now(), target=clone)
        self.assertLess(clone.hp, clone.max_hp)

    def test_reconnect_resends_window_clone_and_stealth(self):
        from bangbang.persistence.battle_persistence import resume_packets
        self.player.linh_hau = 10
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        packets = resume_packets(self.arena)
        (clone,) = self.clones()
        self.assertIn(clone.snapshot(self.now()), packets)
        buffs = [struct.unpack_from('<II', b) for c, b in packets if c == 1558]
        self.assertIn((self.player.id, wukong.CLONE_STEALTH_BUFF), buffs)
        props = [struct.unpack_from('<IBbQQI', b) for c, b in packets if c == 1572]
        slot1 = [p for p in props if p[1] == 1 and p[5] == self.player.id]
        self.assertEqual(slot1[-1][3], self.player.window['ready_at'], 'E resent armed for the chained window')

    def test_checkpoint_round_trip_keeps_window_state(self):
        from bangbang.persistence.battle_persistence import dump_arena, restore_arena
        self.player.linh_hau = 10
        self.dash()
        text = dump_arena(self.arena)
        restored = restore_arena(self.arena.state, text, clock=self.clock)
        player = restored.actors[self.player.id]
        self.assertEqual(player.linh_hau, 10)
        self.assertIsNotNone(player.window)
        restored.tick(self.clock.advance(wukong.CLONE_WINDOW_MS + 10))
        self.assertIsNone(player.window, 'the restored expiry event still closes the restored window')

    def test_death_cleans_up(self):
        self.player.linh_hau = 11
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        self.assertTrue(self.clones())
        self.assertIsNotNone(self.player.window)
        self.player.commit_hp(Decimal(0), self.now())
        self.assertFalse(self.clones())
        self.assertIsNone(self.player.window)
        self.assertEqual(self.player.linh_hau, 0, 'convention: kit resources reset on death')
        self.assertFalse(self.player.has_buff(wukong.CLONE_STEALTH_BUFF, self.now()))
        self.tick(10000)                                # Respawn; stale timers must not fire.
        self.assertTrue(self.player.alive)
        self.assertIsNone(self.player.window)

    def test_keep_on_death_option(self):
        with patch.object(wukong, 'LINH_HAU_KEEP_ON_DEATH', True):
            self.player.linh_hau = 8
            self.player.commit_hp(Decimal(0), self.now())
            self.assertEqual(self.player.linh_hau, 8)

    def test_match_end_freezes_clone_and_rejects_input(self):
        if not self.arena.pk:
            self.skipTest('tank-test arena has no pk state')
        from bangbang.gameplay.modes.pvp.pk_rules import finish
        self.player.linh_hau = 10
        self.dash()
        self.tick(wukong.CLONE_INPUT_GUARD_MS)
        self.cast(1, 900)
        finish(self.arena, self.now())
        self.assertFalse(self.arena.pending, 'every timer (window, stealth, clone) is dropped with the match')
        points = self.player.linh_hau
        self.cast(1, 900)
        self.assertEqual(self.player.linh_hau, points)

    # ---------- damage ----------
    def tanks(self):
        return [a for a in self.arena.actors.values() if wukong.enemy_tank(a) and a.camp != self.player.camp]

    def raw_damage(self, fn):
        calls = []
        real = TankActions.damage

        def spy(actor, raw, now, **kwargs):
            if actor is self.player and kwargs.get('target') in self.tanks():
                calls.append((kwargs.get('target'), raw, kwargs))
            return real(actor, raw, now, **kwargs)
        with patch.object(TankActions, 'damage', spy):
            fn()
        return calls

    def test_tip_boundary(self):
        power = self.player.combat_stat('iAttack', self.now())
        edge = 192 * wukong.TIP_RATIO
        for distance, ratio in ((math.floor(edge), Decimal(2)), (math.ceil(edge), 2 * (1 + wukong.TIP_BONUS)),
                                (192, 2 * (1 + wukong.TIP_BONUS))):
            self.target.position = (PLAYER[0] + distance, 540)
            self.player.position = PLAYER
            (call,) = self.raw_damage(self.sweep)
            self.assertEqual(call[1], power * ratio, distance)
        self.target.position = (PLAYER[0] + 193, 540)
        self.assertFalse(self.raw_damage(self.sweep), 'outside the sweep radius')

    def test_spin_tip_bonus(self):
        power = self.player.combat_stat('iAttack', self.now())
        self.target.position = (PLAYER[0] + 200, 540)
        (call,) = self.raw_damage(self.spin)
        self.assertEqual(call[1], power * Decimal('1.77') * (1 + wukong.SPIN_TIP_BONUS))

    def test_target_outside_the_sweep_angle_is_missed(self):
        self.target.position = (PLAYER[0], 540 + 150)  # 90 degrees off the aim is the edge...
        self.assertTrue(self.raw_damage(lambda: self.sweep(700, 540)))
        self.target.position = (PLAYER[0] - 20, 540 + 150)  # ...slightly behind is out.
        self.assertFalse(self.raw_damage(lambda: self.sweep(700, 540)))

    def test_armor_break_stacks_to_three_and_expires(self):
        bonuses = []
        for _ in range(5):
            (call,) = self.raw_damage(self.sweep)
            bonuses.append(call[2]['penetration_bonus'])
            self.target.hp = self.target.max_hp
        self.assertEqual(bonuses, [0, Decimal('.05'), Decimal('.10'), Decimal('.15'), Decimal('.15')])
        (call,) = self.raw_damage(self.spin)
        self.assertEqual(call[2]['penetration_bonus'], Decimal('.15'), 'applies to all of Wukong\'s hits')
        self.tick(wukong.ARMOR_BREAK_MS + 10)
        (call,) = self.raw_damage(self.spin)
        self.assertEqual(call[2]['penetration_bonus'], 0)

    def test_armor_break_goes_through_engine_penetration(self):
        self.target.stats['iArmor'] = '300'
        self.player.stats['iCentesis'] = '0'
        losses = []
        for _ in range(2):
            self.target.hp = self.target.max_hp
            self.target.position = (600, 540)
            self.sweep()
            losses.append(self.target.max_hp - self.target.hp)
        ratio = losses[1] / losses[0]
        # Armor 300 -> 285 after one 5% stack: factor 300/600 -> 300/585.
        self.assertAlmostEqual(float(ratio), 600 / 585, places=2)

    def test_ultimate_execute_scales_with_missing_hp(self):
        power = self.player.combat_stat('iAttack', self.now())
        base = power * Decimal('4.87')
        for fraction in (Decimal(1), Decimal('.5'), Decimal('.1'), Decimal('.01')):
            self.player.position = PLAYER
            self.target.position = (700, 540)
            self.target.hp = self.target.max_hp * fraction
            calls = [c for c in self.raw_damage(self.ult) if c[0] is self.target]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], base * (1 + wukong.EXECUTE_BONUS_MAX * (1 - fraction)), fraction)
            self.assertNotIn('school', calls[0][2], 'physical damage, not true damage')
            self.target.hp = self.target.max_hp

    def test_ultimate_execute_per_target(self):
        power = self.player.combat_stat('iAttack', self.now())
        others = {self.add_enemy(50, (740, 520)): Decimal('.25'), self.add_enemy(51, (740, 560)): Decimal('.8')}
        self.target.position = (700, 540)
        self.target.hp = self.target.max_hp
        for other, fraction in others.items():
            other.hp = other.max_hp * fraction
        calls = {c[0]: c[1] for c in self.raw_damage(self.ult)}
        base = power * Decimal('4.87')
        self.assertEqual(calls[self.target], base)
        for other, fraction in others.items():
            self.assertEqual(calls[other], base * (1 + wukong.EXECUTE_BONUS_MAX * (1 - fraction)))

    def test_damage_stays_in_pipeline_and_caps(self):
        # Wukong never calls a private formula: every hit is TankActions.damage,
        # so the 80% mitigation cap / immunity / shields still apply.
        self.target.info['damage_immune'] = True
        with patch.object(type(self.target), 'damage_immune', lambda *a, **k: True):
            self.target.hp = self.target.max_hp * Decimal('.01')
            self.ult()
        self.assertEqual(self.target.hp, self.target.max_hp * Decimal('.01'), 'immunity still wins over execute')
        self.target.info.pop('damage_immune')
        self.target.add_shield(1, Decimal(100000), self.now())
        self.target.hp = self.target.max_hp
        self.sweep()
        self.assertEqual(self.target.hp, self.target.max_hp, 'shields absorb tip/armor-break hits')

    # ---------- regression ----------
    def test_existing_kit_still_works(self):
        now = self.now()
        self.assertTrue(self.player.has_buff(310101, now))
        self.spin()
        self.assertTrue(self.player.has_buff(310111, self.now()), 'spin empowers the next basic')
        self.assertEqual(self.player.cooldowns[10] - (self.now() - 120), self.player.skill_cooldown(8000, 10))
        self.dash()
        now = self.now()
        self.assertTrue(self.player.has_buff(310204, now))
        cd = self.player.cooldowns[1]
        self.target.damage(Decimal(50), now, target=self.player)
        self.assertFalse(self.player.has_buff(310204, now), 'reactive shield triggers on skill damage')
        self.assertLess(self.player.cooldowns[1], cd)
        self.player.remove_buff(310111, self.now())
        self.ult()
        self.assertIsNone(self.player.vanish)
        self.assertFalse(self.player.has_buff(310111, self.now()), 'the ultimate no longer empowers the next basic')


class KakashiBorrowsWukongTest(WukongBase):
    tank_id = 10000055
    bot_tank = 10000036

    def test_borrowed_e_is_the_plain_dash(self):
        player, donor = self.player, self.target
        donor.position = (700, 540)
        player.mp = 100
        donor.linh_hau = 50                         # The donor's own points are not lent.
        copied = self.arena.handle_for(player.id, 503, struct.pack('<IIBhh', self.arena.scene_id, donor.id, 1, 700, 540))
        if not copied:
            self.skipTest('Kakashi could not copy in this arena setup')
        self.tick(10500)
        player.mp = 100
        player.cooldowns[1] = 0
        self.assertTrue(self.arena.handle_for(player.id, 503, struct.pack('<IIBhh', self.arena.scene_id, 0, 1, 900, 540)))
        self.assertTrue(player.has_buff(310204, self.now()), 'Kakashi gets the dash and its reactive shield')
        self.assertFalse([a for a in self.arena.actors.values() if isinstance(a, wukong.WukongClone)])
        self.assertEqual(donor.linh_hau, 50)


class HeadlessRegressionTest(unittest.TestCase):
    def test_bot_match_with_wukong_runs(self):
        from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld
        world = SimulationWorld()
        world.reset(HeadlessMatchConfig(team_size=2, rl_actors_camp1=1, rl_actors_camp2=0,
                                        camp1_tanks=(10000036, 10000036), camp2_tanks=(10000036, 10000019),
                                        bot_attacks=True, max_steps=1500), seed=7)
        result = None
        for _ in range(1500):
            result = world.step()
            if result.done or result.truncated:
                break
        wukongs = [a for a in world.arena.actors.values() if isinstance(a, wukong.WukongActions)]
        self.assertGreaterEqual(len(wukongs), 3)
        self.assertTrue(result.truncated or result.done)


if __name__ == '__main__':
    unittest.main()
