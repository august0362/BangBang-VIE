"""Kakashi shocks: click-only charges, 3 s fade, 20 cap and the four storm tiers.

Run from the project root:  python -m unittest tools.test_kakashi_shock_rules -v
"""
import struct
import unittest
from unittest.mock import patch

from tools.test_ichigo_assassin_rules import PLAYER, Base as _Base
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks import kakashi

BLINK, SHOCK, STUN = kakashi.BLINK_BUFF, kakashi.SHOCK_BUFF, kakashi.STUN_BUFF


class KakashiShockTest(_Base):
    tank_id = 10000055

    def setUp(self):
        super().setUp()
        self.assertIsInstance(self.player, kakashi.KakashiActions)
        self.target.max_hp = self.target.hp = D(10**7)
        # Damage formulas are tested elsewhere: record what the kit asks for.
        self.hits = []
        real = self.player.damage
        def damage(raw, now, **kw):
            if kw.get('target') is self.target: self.hits.append((raw, kw.get('school')))
            return real(raw, now, **kw)
        self.player.damage = damage

    def give(self, shocks):
        self.player.shocks = shocks
        self.player._sync_charges(self.now())

    def stand(self, distance):
        self.player.position, self.player.motion = PLAYER, None
        self.target.position, self.target.motion = (PLAYER[0]+distance, PLAYER[1]), None

    def slot(self, slot):
        return struct.unpack_from('<I', self.player._cooldown(slot)[1])[0]

    def roll(self, value):
        return patch.object(self.arena.rng, 'random', return_value=value)

    def test_chakra_spawn_regen_cap_and_snapshot(self):
        from bangbang.services.battle_entry import actor_info
        def hud():
            return struct.unpack_from('<ii', actor_info(self.player, self.now()), -12)
        self.assertEqual(hud(), (200, 200))
        self.player._resource(-15)
        self.tick(1000)
        self.assertEqual(hud(), (191, 200))
        self.tick(1000)
        self.assertEqual(hud(), (197, 200))
        self.tick(1000)
        self.assertEqual(hud(), (200, 200))
        self.player._resource(-100)
        self.player.on_spawn(self.now())
        self.assertEqual(hud(), (200, 200))

    def test_r_gives_two_charges_that_fade_together(self):
        self.stand(600)
        self.cast(10, 800)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (2, 0))
        self.assertEqual(self.player.active_buffs[(self.player.id, BLINK)][1], self.now()+3000)
        self.assertEqual(self.player.buff_stacks[BLINK], 2)
        self.assertFalse(self.cast(10, 800))
        self.tick(2990)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (2, 0))
        self.tick(20)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (0, 2))
        self.assertFalse(self.player.has_buff(BLINK, self.now()))
        self.tick(60000)
        self.assertTrue(self.player.has_buff(SHOCK, self.now()), 'a shock is held until spent')

    def test_kamui_manual_close_is_the_only_third_charge(self):
        self.player.mp = 150
        self.assertTrue(self.cast(2, *PLAYER))
        self.assertEqual(len(self.player.blinks), 2)
        self.tick(400)
        self.assertFalse(self.cast(2, *PLAYER))
        self.assertEqual(len(self.player.blinks), 2)
        self.tick(1000)
        self.assertTrue(self.cast(2, *PLAYER))
        self.assertIsNone(self.player.kamui)
        self.assertEqual(len(self.player.blinks), 3)
        self.assertFalse(self.cast(2, *PLAYER))
        self.tick(1700)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (1, 2))
        self.tick(1400)
        self.assertEqual(self.player.shocks, 3)

    def test_kamui_natural_end_keeps_two_and_unlocks_storm_at_five(self):
        self.player.mp = 150
        self.give(3)
        self.assertTrue(self.cast(2, *PLAYER))
        self.tick(3100)
        self.assertEqual(self.player.shocks, 5)
        self.assertEqual(self.slot(2), 330311)
        self.tick(400)
        self.assertIsNone(self.player.kamui)
        self.assertEqual(self.slot(2), kakashi.STORM_SKILL)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (0, 5))

    def test_copy_tap_and_first_cast_give_one_each(self):
        self.assertTrue(self.copy_e())
        self.assertEqual(len(self.player.blinks), 1)
        self.tick(100)
        self.assertFalse(self.copy_e())
        self.assertEqual(len(self.player.blinks), 1)
        self.tick(220)
        self.assertTrue(self.copy_e())
        self.assertEqual(len(self.player.blinks), 2)
        self.tick(3100)
        self.assertEqual(self.player.shocks, 2)

    def test_two_charges_fade_one_by_one(self):
        self.player._empower(self.now()); self.tick(1000); self.player._empower(self.now())
        self.assertEqual(self.player.buff_stacks[BLINK], 2)
        self.tick(2010)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (1, 1))
        self.tick(1000)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (0, 2))

    def test_auto_fire_never_spends(self):
        self.stand(60); self.give(3); self.player._empower(self.now())
        self.player.cooldowns[0] = 0
        self.assertTrue(self.cast(0, 700, auto=True))
        self.assertEqual((len(self.player.blinks), self.player.shocks), (1, 3))
        self.assertEqual(self.player.position, PLAYER)

    def test_click_spends_blink_first_and_ignores_fire_interval(self):
        self.stand(300); self.give(2); self.player._empower(self.now())
        self.player.cooldowns[0] = self.now()+5000
        with self.roll(.69):
            self.assertTrue(self.cast(0, 800))
            self.assertEqual((len(self.player.blinks), self.player.shocks), (0, 2))
            self.tick(600)
        self.assertGreater(self.player.position_at(self.now())[0], PLAYER[0]+200)
        self.assertEqual(len(self.hits), 1)
        self.assertEqual(self.hits[0], (self.player.combat_stat('iEgAtk', self.now()), 'energy'))
        self.assertTrue(self.target.has_buff(STUN, self.now()))

    def test_blink_stun_is_70_percent(self):
        self.stand(300); self.player._empower(self.now())
        with self.roll(.70):
            self.cast(0, 800); self.tick(600)
        self.assertEqual(len(self.hits), 1)
        self.assertFalse(self.target.has_buff(STUN, self.now()))

    def test_plain_shock_lands_on_the_chosen_point(self):
        self.stand(400); self.give(2); gun = self.player.cooldowns[0] = self.now()+5000
        with self.roll(.24): self.cast(0, PLAYER[0]+300)
        self.assertEqual((self.player.position, self.player.shocks), (PLAYER, 1))
        self.assertEqual(self.player.cooldowns[0], gun, 'a shock never delays the gun')
        self.assertEqual(self.hits, [(self.player.combat_stat('iEgAtk', self.now())*D('.6'), 'energy')])
        self.assertEqual(self.target.active_buffs[(self.target.id, STUN)][1], self.now()+500)
        self.tick(600); self.stand(400)
        with self.roll(.25): self.cast(0, PLAYER[0]+300)
        self.assertEqual(self.player.shocks, 0)
        self.assertFalse(self.target.has_buff(STUN, self.now()))
        self.stand(110); self.give(1); self.hits.clear(); self.cast(0, PLAYER[0]+300)
        self.assertEqual(self.hits, [], '190 px from the chosen point')

    def test_only_the_plain_shock_heals_15_percent(self):
        def healed(act):
            self.player.hp = D(1); seen = []
            with patch.object(self.player, 'restore_hp', side_effect=lambda amount, now: seen.append(amount) or []):
                before = self.target.hp; act()
            return sum(seen), before-self.target.hp
        self.stand(300); self.give(1)
        heal, lost = healed(lambda: self.cast(0, PLAYER[0]+300))
        self.assertGreater(lost, 0)
        self.assertAlmostEqual(float(heal), float(lost)*.15, places=3)
        self.assertEqual(self.target.buff_sources[kakashi.DRAIN_MARK], self.player.id)
        self.assertTrue(self.target.has_buff(kakashi.DRAIN_MARK, self.now()))
        self.tick(600); self.assertFalse(self.target.has_buff(kakashi.DRAIN_MARK, self.now()))
        self.stand(300); self.give(5)
        heal, lost = healed(lambda: self.cast(2, PLAYER[0]+300))
        self.assertGreater(lost, 0); self.assertEqual(heal, 0)
        self.assertFalse(self.target.has_buff(kakashi.DRAIN_MARK, self.now()))

    def test_plain_shock_range_is_480(self):
        for distance, hit in ((598, True), (602, False)):
            self.stand(distance); self.give(1); self.hits.clear()
            self.cast(0, PLAYER[0]+900)
            self.assertEqual(len(self.hits), int(hit))

    def test_auto_fire_keeps_its_rhythm_while_charges_are_held(self):
        self.stand(600); self.give(3); self.player.cooldowns[0] = 0
        self.assertTrue(self.cast(0, 700, auto=True))
        due = self.player.cooldowns[0]; interval = due-self.now()
        self.tick(interval-100)
        self.assertFalse(self.cast(0, 700, auto=True), '100 ms early')
        self.tick(80)
        self.assertTrue(self.cast(0, 700, auto=True), '20 ms early')
        self.assertEqual(self.player.cooldowns[0], due+interval, 'no faster than the gun')
        self.assertEqual(self.player.shocks, 3)

    def test_strike_marker_plays_lightning(self):
        self.stand(110); self.give(1); self.cast(0, PLAYER[0]+110)
        with patch.object(self.player, 'remove_object', wraps=self.player.remove_object) as spy:
            self.tick(100)
        self.assertTrue(any(c.kwargs.get('destroyed') for c in spy.call_args_list))

    def test_storm_covers_kamui_until_released(self):
        self.give(4); self.assertEqual(self.slot(2), 330301)
        self.give(5); self.assertEqual(self.slot(2), kakashi.STORM_SKILL)
        self.player.mp = 150; self.player.cooldowns[2] = self.now()+9000
        self.assertTrue(self.cast(2, *PLAYER))
        self.assertIsNone(self.player.ready); self.assertIsNone(self.player.kamui)
        self.assertEqual((self.player.mp, self.player.shocks, len(self.player.blinks)), (160, 0, 0))  # +10 on hit
        self.assertEqual(self.slot(2), 330301)
        self.player.cooldowns[2] = 0
        self.tick(16); self.assertFalse(self.cast(2, *PLAYER), 'repeated packet')
        self.assertEqual(self.player.mp, 160)
        self.tick(400); self.cast(2, *PLAYER); self.tick(400)
        self.assertIsNotNone(self.player.kamui, 'Kamui opens after the release')

    def test_open_kamui_keeps_its_recast(self):
        self.player.mp = 150; self.cast(2, *PLAYER); self.tick(400)
        self.give(5); self.assertEqual(self.slot(2), 330311)

    def test_storm_damage_radius_and_unspent_charges_by_tier(self):
        for shocks, radius, power, left in ((5, 228, '3.15', 0), (9, 228, '3.15', 4), (10, 288, '3.6', 0),
                                            (15, 345.6, '4.32', 0), (20, 414.72, '5.184', 0)):
            with self.subTest(shocks=shocks):
                for distance, hit in ((radius-2, True), (radius+2, False)):
                    self.tick(2000)
                    self.stand(600+int(distance)); self.give(shocks); self.hits.clear()
                    self.assertEqual(self.slot(2), kakashi.STORM_SKILL+shocks//5-1)
                    power_now = self.player.combat_stat('iEgAtk', self.now())
                    with self.roll(.99): self.assertTrue(self.cast(2, PLAYER[0]+700))
                    self.assertEqual(self.hits, [(power_now*D(power), 'energy')] if hit else [])
                    self.assertEqual(self.player.shocks, left)

    def test_cap_is_20(self):
        self.give(20); self.player._empower(self.now()); self.tick(3010)
        self.assertEqual((self.player.shocks, self.player.buff_stacks[SHOCK]), (20, 20))

    def test_death_clears_everything(self):
        self.give(7); self.player._empower(self.now())
        self.player.passive_ready_at = self.now()+10**6
        self.player.commit_hp(D(0), self.now())
        self.assertFalse(self.player.alive)
        self.assertEqual((self.player.blinks, self.player.shocks), ([], 0))
        self.tick(4000)
        self.assertEqual(self.player.shocks, 0)

    def test_checkpoint_keeps_charges_and_their_countdown(self):
        from bangbang.persistence import battle_persistence
        del self.player.damage
        self.give(7); self.player._empower(self.now()); self.tick(1000)
        self.player.cooldowns[0] = 0
        saved = battle_persistence.dump_arena(self.arena)
        self.arena = battle_persistence.restore_arena(self.arena.state, saved, self.clock)
        self.player = self.arena.player
        self.assertEqual((len(self.player.blinks), self.player.shocks), (1, 7))
        self.tick(1990)
        self.assertEqual(self.player.shocks, 7)
        self.tick(20)
        self.assertEqual((len(self.player.blinks), self.player.shocks), (0, 8))

    def copy_e(self):
        self.stand(300); self.player.cooldowns[1] = 0
        request = struct.pack('<IIBhh', self.arena.scene_id, self.target.id, 1, 800, 540)
        return self.arena.handle_for(self.player.id, 503, request)

    def drop_e(self):
        return self.arena.handle_for(self.player.id, 503,
            struct.pack('<IIBhhB', self.arena.scene_id, 0, 1, 0, 0, 1))

    def test_holding_e_drops_an_unused_copy(self):
        self.assertFalse(self.drop_e(), 'nothing copied')
        self.assertTrue(self.copy_e())
        self.assertNotEqual(self.slot(1), 330201)
        due, mp, blinks = self.now() + 5000, self.player.mp, len(self.player.blinks)
        self.assertGreater(self.player.cooldowns[1], due)
        self.assertTrue(self.drop_e())
        self.assertIsNone(self.player.borrowed)
        self.assertEqual(self.slot(1), 330201)
        self.assertEqual((self.player.cooldowns[1], self.player.mp, len(self.player.blinks)), (due, mp, blinks))
        self.tick(50)
        self.assertEqual(self.player.borrow_sessions, {})
        self.assertTrue(self.copy_e(), 'can copy again')

    def test_a_repeated_copy_packet_does_not_use_the_copy(self):
        self.copy_e(); serial = self.player.borrowed
        self.tick(16); self.copy_e()
        self.assertEqual(self.player.borrowed, serial)
        self.assertFalse(self.player.borrow_sessions[serial]['used'])

    def test_wolf_taunt_spends_no_charge(self):
        from bangbang.gameplay.tanks.wolf import WolfActions
        self.stand(100); self.give(6); self.player._empower(self.now())
        wolf = WolfActions(self.arena, self.target.id, self.target.info, self.target.camp, self.target.position)
        wolf.position = self.target.position
        self.arena.actors[wolf.id] = wolf
        with patch.object(self.player, 'cast', wraps=self.player.cast) as spy:
            wolf._taunt(self.player, self.now())
        self.assertTrue(spy.called)
        self.assertEqual((self.player.shocks, len(self.player.blinks)), (6, 1))
        self.assertFalse(self.player.auto_basic)

    def test_recap_names_the_storm(self):
        self.stand(110); self.give(10)
        seen = []
        with patch.object(self.player, '_shock', side_effect=lambda *a, **k: seen.append(self.arena.recap_action) or []):
            self.cast(2, PLAYER[0]+110)
        self.assertEqual(seen[0][:3], (self.player.id, 330322, 2))


if __name__ == '__main__':
    unittest.main()
