"""Kakashi copied Ulti (slot 2) and R (slot 10) tests for Part 5 (tanks 86-100).

Run from the project root:
    python -m unittest tools.test_kakashi_copied_p5 -v
"""
import pathlib
import random
import struct
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'server') not in sys.path:
    sys.path.insert(0, str(ROOT / 'server'))

from bangbang.engine.battle_runtime import BattleArena, TankActions, tank_action_classes
from bangbang.engine.combat_math import D
from bangbang.engine.headless import VirtualClock
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.gameplay.tanks.borrowing.borrowed_e_rules import NO_R
from bangbang.gameplay.tanks.kakashi import KakashiActions

KAKASHI = 10000055
PLAYER = (620, 1180)
COPY_ID = 330201
PART5 = (86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100)


def _bot(tank_id, object_id=2):
    return dict(object_id=object_id, acct_id=1200 + object_id, tank_id=tank_id,
                tank_level=1, name=f'B{object_id}', side='enemies')


class P5Base(unittest.TestCase):
    def make(self, donor, slot, *, copy=True, dist=150, form_state=None, extra_bots=(), target_hp=10**6):
        clock = VirtualClock()
        state = dict(
            char_id=555, name='T', tank_id=KAKASHI if copy else 10000000 + donor, tank_level=1,
            room=dict(map_id=19, camp=1, mode=3, room_type=2, tank_test=True),
            battle=dict(scene_id=589),
            bots=[_bot(10000019, 2), *(_bot(t, 3 + i) for i, t in enumerate(extra_bots))],
        )
        arena = BattleArena(state, clock=clock, rng=random.Random(4))
        arena.tick(clock.advance(3100))
        arena.rng.random = lambda: 0.5
        p, t = arena.player, arena.actors[2]
        p.position, p.motion = PLAYER, None
        t.position, t.motion = (PLAYER[0] + dist, PLAYER[1]), None
        p.max_hp, p.hp = D(10000), D(6000)
        t.max_hp = t.hp = D(target_hp)
        p.stats = dict(p.stats, iHp='10000', iSpeed='150', iFireInterv='900')
        p.mp = 150
        p.passive_ready_at = 2**60 if hasattr(p, 'passive_ready_at') else 0
        own = slot
        if copy:
            full = 10000000 + donor
            fs = dict(form_state or {})
            if donor == 98 and slot == 2:
                fs.setdefault('orb_count', 3)
            p.borrow_serial = 1
            s = p.borrow_sessions[1] = dict(
                serial=1, tank=full, slot=slot, generation=p.generation,
                used=False, copied_at=clock() - 999, cooldown=20000, form_state=fs,
            )
            p.borrowed = 1
            v = executor(p, 1)
            s['base_skill'] = v.native_slot(slot)[0]
            s['base_basic'] = v.native_slot(0)[0]
            own = 1
        else:
            p.cooldowns[slot] = 0
            if donor == 98 and slot == 2:
                p.orb_count = 3
        return arena, clock, p, t, own

    def step(self, arena, clock, ms, dt=20):
        for _ in range(ms // dt):
            arena.tick(clock.advance(dt))
        rem = ms % dt
        if rem:
            arena.tick(clock.advance(rem))

    def cast(self, arena, slot, x, y=PLAYER[1], target=2):
        payload = struct.pack('<IIBhh', arena.scene_id, target, slot, int(x), int(y))
        if slot == 0:
            payload += b'\x01'
        return arena.handle_for(1, 503, payload)

    def slot_id(self, p, slot=1):
        return struct.unpack_from('<I', p._cooldown(slot)[1])[0]

    def aim(self, arena, x, y):
        return arena.handle_for(1, 514, struct.pack('<Ihh', arena.scene_id, int(x), int(y)))

    def assert_clean(self, p, clock):
        now = clock()
        self.assertIsNone(p.borrowed)
        self.assertEqual(len(p.borrow_sessions), 0)
        self.assertFalse(p.is_untargetable())
        self.assertFalse(p.damage_immune('physical', now))
        self.assertEqual(p._speed(now), 150)


class Part5CopyTest(P5Base):
    def _no_stat(self):
        return patch.object(TankActions, 'combat_stat', lambda s, k, n: D(1000))

    def _vis(self):
        return patch('bangbang.ai.legacy_policy.team_visible', return_value=True)

    def _obs(self):
        return patch('bangbang.ai.legacy_policy.observable', return_value=True)

    # --- 86 Cửu Vĩ Hồ ---
    def test_86_fox_ulti_and_r(self):
        with self._no_stat(), self._vis():
            a, c, p, t, own = self.make(86, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 200)
            self.assertTrue(t.has_buff(360311, c()))
            self.assertFalse(p.has_buff(360102, c()))
            self.assertEqual(self.slot_id(p), COPY_ID)
            self.step(a, c, 4000)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(86, 10)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 1000)
            self.assertLess(t.hp, hp0)
            self.assertTrue(t.has_buff(360202, c()))
            self.assertTrue(t.has_buff(360203, c()))
            self.assertFalse(p.has_buff(360102, c()))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

    # --- 87 Dương Tiễn ---
    def test_87_erlang_ulti_and_r_mark_basic(self):
        with self._no_stat():
            a, c, p, t, own = self.make(87, 2)
            php0 = p.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 700)
            self.assertGreater(p.hp, php0)
            self.assertFalse(t.has_buff(361111, c()))
            self.assertFalse(t.has_buff(361112, c()))
            self.assertFalse(p.has_buff(361113, c()))
            self.assertFalse(p.has_buff(361114, c()))
            self.assertEqual(self.slot_id(p), 361601)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 700)
            self.assertEqual(self.slot_id(p), 361611)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 900)
            self.assertEqual(self.slot_id(p), 361701)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 4500)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(87, 10)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.assertTrue(t.has_buff(361403, c()))
            self.assertTrue(t.has_buff(361111, c()))  # Mark reuses 361111 armor shred.
            self.assertFalse(t.has_buff(361112, c()))
            self.assertFalse(p.has_buff(361113, c()))
            self.assertFalse(p.has_buff(361114, c()))
            hp_after_r = t.hp
            php_after_r = p.hp
            self.step(a, c, 100)
            self.assertTrue(self.cast(a, 0, PLAYER[0] + 150))
            self.step(a, c, 600)
            self.assertLess(t.hp, hp_after_r - D(1000))
            self.assertEqual(p.hp - php_after_r, D(300))  # Basic (150) + R hit 2 (150).
            self.assertTrue(t.has_buff(361901, c()))
            self.step(a, c, 7000)
            self.assert_clean(p, c)

    # --- 88 Gilgamesh ---
    def test_88_gilgamesh_ulti_and_r(self):
        with self._no_stat():
            a, c, p, t, own = self.make(88, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 200)
            self.assertTrue(p.cc_immune(c()))
            self.step(a, c, 1500)
            self.assertFalse(t.has_buff(362103, c()))
            self.assertFalse(t.has_buff(362107, c()))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(88, 10)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.assertTrue(p.has_buff(362401, c()))
            self.assertTrue(p.has_buff(362403, c()))
            self.assertTrue(p.has_buff(362402, c()))
            self.step(a, c, 5000)
            self.assert_clean(p, c)

    # --- 89 Star Lord ---
    def test_89_starlord_ulti_kill_heal_and_r(self):
        with self._no_stat():
            a, c, p, t, own = self.make(89, 2, target_hp=100)
            php0 = p.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 400)
            self.assertEqual(p.hp - php0, D(1000))
            self.assertTrue(p.has_buff(364307, c()))
            self.assertFalse(t.has_buff(364102, c()))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(89, 10)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 250))
            self.step(a, c, 1000)
            self.assertLess(t.hp, hp0)
            self.assertFalse(t.has_buff(364102, c()))
            self.step(a, c, 3000)
            self.assert_clean(p, c)

    # --- 90 Natsu ---
    def test_90_natsu_ulti_and_r_both_forms(self):
        with self._no_stat():
            a, c, p, t, own = self.make(90, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 600)
            self.assertFalse(p.has_buff(365102, c()))
            self.assertTrue(p.has_buff(365405, c()))
            self.step(a, c, 10500)
            self.assert_clean(p, c)

            # Normal R
            a, c, p, t, own = self.make(90, 10, form_state={'flame_dragon': False})
            self.assertEqual(self.slot_id(p), 365301)
            php0 = p.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 700)
            self.assertEqual(p.hp, php0)
            self.assertFalse(p.has_buff(365102, c()))
            self.assertTrue(p.has_buff(365303, c()))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

            # Flame dragon R
            a, c, p, t, own = self.make(90, 10, form_state={'flame_dragon': True})
            self.assertEqual(self.slot_id(p), 365601)
            php0 = p.hp
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 700)
            self.assertGreater(p.hp, php0)
            self.assertLess(t.hp, hp0)
            self.assertTrue(p.has_buff(365604, c()))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

    # --- 91 Tào Tháo ---
    def test_91_caocao_ulti_no_passive_aura_on_kill_and_giveup_and_r(self):
        with self._no_stat(), self._vis():
            # Kill during Ulti must NOT refresh R aura (passive leak fix).
            a, c, p, t, own = self.make(91, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 500)
            v = executor(p, 1)
            old_end = v.aura['end']
            self.step(a, c, 4000)
            t.damage_credit = (p.id, p.generation)
            t.commit_hp(D(0), c())
            self.assertEqual(v.aura['end'], old_end)
            self.step(a, c, 6000)
            self.assert_clean(p, c)

            # Give up grapple early (self-stun allowed via _held_by_others).
            a, c, p, t, own = self.make(91, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 500)
            self.assertIsNotNone(p.hostage)
            dropped = p.drop_borrowed(c())
            self.assertTrue(dropped)
            self.assertIsNone(p.borrowed)
            self.assertIsNone(p.hostage)

            # R aura
            a, c, p, t, own = self.make(91, 10)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 1200)
            self.assertLess(t.hp, hp0)
            self.assertTrue(p.has_buff(366401, c()))
            self.step(a, c, 5000)
            self.assert_clean(p, c)

    # --- 92 Hades ---
    def test_92_hades_ulti_and_no_r(self):
        self.assertIn(10000092, NO_R)
        with self._no_stat(), self._vis():
            a, c, p, t, own = self.make(92, 2)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 500)
            self.assertTrue(p.is_untargetable())
            self.step(a, c, 700)
            self.assertFalse(p.is_untargetable())
            self.assertLess(t.hp, hp0)
            self.assertTrue(t.has_buff(367311, c()))
            self.step(a, c, 5000)
            self.assert_clean(p, c)

    # --- 93 Sasuke ---
    def test_93_sasuke_ulti_susanoo_burn_and_r_ward(self):
        with self._no_stat(), self._vis():
            a, c, p, t, own = self.make(93, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.assertFalse(t.has_buff(368102, c()))  # Passive burn suppressed
            self.assertEqual(self.slot_id(p, 0), 368310)
            self.assertEqual(self.slot_id(p, 1), 368320)
            self.assertTrue(self.cast(a, 0, PLAYER[0] + 150))
            self.step(a, c, 500)
            self.assertTrue(t.has_buff(368311, c()))  # Susanoo basic burns
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 1200)
            self.assertFalse(t.has_buff(368102, c()))  # Arrow does not apply passive burn
            self.step(a, c, 8000)
            self.assert_clean(p, c)

            # R block -> stealth -> follow-up +30 MP & 3-hit ward 368414
            a, c, p, t, own = self.make(93, 10)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 100)
            t.damage(300, c(), target=p, basic=True)
            self.assertEqual(self.slot_id(p), 368410)
            p.mp = 100
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 200)
            self.assertGreaterEqual(p.mp, 130)
            self.assertTrue(p.has_buff(368414, c()))
            hp0 = p.hp
            for _ in range(3):
                t.damage(500, c(), target=p, school='energy')
            self.assertEqual(p.hp, hp0)
            self.assertFalse(p.has_buff(368414, c()))
            t.damage(500, c(), target=p, school='energy')
            self.assertEqual(p.hp, hp0 - D(500))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

    # --- 94 Lạc Long Quân ---
    def test_94_laclongquan_ulti_and_r(self):
        with self._no_stat(), self._vis():
            a, c, p, t, own = self.make(94, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.assertEqual(self.slot_id(p, 0), 387311)
            self.assertEqual(self.slot_id(p, 1), 387321)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 1200)
            self.assertTrue(t.has_buff(387327, c()))
            self.step(a, c, 8000)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(94, 10)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.assertTrue(p.has_buff(387405, c()))
            self.assertTrue(t.has_buff(387402, c()))
            self.step(a, c, 3000)
            self.assert_clean(p, c)

    # --- 95 Kurumi ---
    def test_95_kurumi_ulti_and_r_clone(self):
        with self._no_stat(), self._vis(), self._obs():
            a, c, p, t, own = self.make(95, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 1000)
            self.assertTrue(t.has_buff(370306, c()))
            self.step(a, c, 4000)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(95, 10, dist=250)
            clone_hits = []
            orig = TankActions.damage
            def track(s, raw, now, **kw):
                if s.info.get('npc_template') == 370402:
                    clone_hits.append((float(raw), bool(kw.get('basic'))))
                return orig(s, raw, now, **kw)
            with patch.object(TankActions, 'damage', track):
                self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
                self.step(a, c, 11000)
            self.assertGreater(sum(h[1] for h in clone_hits), 0)
            self.assertGreater(sum(not h[1] for h in clone_hits), 0)
            self.assert_clean(p, c)

    # --- 96 Kirito ---
    def test_96_kirito_ulti_steer_and_r(self):
        with self._no_stat():
            a, c, p, t, own = self.make(96, 2)
            with patch.object(KakashiActions, 'damage_bonus', lambda s, tg: D(1)):
                self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
                v = executor(p, 1)
                self.aim(a, PLAYER[0], PLAYER[1] + 300)
                self.assertEqual(v.vanish['dest'], (PLAYER[0], PLAYER[1] + 300))
                self.step(a, c, 1600)
                self.assertFalse(p.has_buff(371121, c()))
            self.step(a, c, 2000)
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(96, 10)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 700)
            self.assertTrue(t.has_buff(371405, c()))
            self.assertFalse(p.has_buff(371121, c()))
            self.step(a, c, 2000)
            self.assert_clean(p, c)

    # --- 97 Magneto ---
    def test_97_magneto_ulti_and_r(self):
        with self._no_stat():
            a, c, p, t, own = self.make(97, 2)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 6500)
            self.assertLess(t.hp, hp0)
            self.assertFalse(p.has_buff(372102, c()))
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(97, 10)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 2000)
            self.assertLess(t.hp, hp0)
            self.assertFalse(p.has_buff(372102, c()))
            self.assert_clean(p, c)

    # --- 98 Tư Mã Ý ---
    def test_98_simayi_ulti_3_orbs_and_r_reduce(self):
        with self._no_stat(), self._vis():
            a, c, p, t, own = self.make(98, 2)
            self.assertEqual(self.slot_id(p), 373340)
            hp0 = t.hp
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 2500)
            self.assertLess(t.hp, hp0)
            self.assertFalse(p.has_buff(373102, c()))
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(98, 10)
            p.cooldowns[2] = c() + 20000
            p.cooldowns[10] = c() + 10000
            v = executor(p, 1)
            before_ids = set(a.actors)
            v._new_orb((PLAYER[0] + 80, PLAYER[1]), D(1000), p.generation, c())
            orb_id = next(iter(set(a.actors) - before_ids))
            a.actors[orb_id].info['borrow_session'] = 1
            cd2, cd10 = p.cooldowns[2], p.cooldowns[10]
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 800)
            self.assertLess(p.cooldowns[2], cd2)
            self.assertLess(p.cooldowns[10], cd10)
            self.step(a, c, 10500)
            self.assert_clean(p, c)

    # --- 99 Hoa Mộc Lan ---
    def test_99_mulan_ulti_and_r_late_follow_up(self):
        with self._no_stat(), self._obs():
            a, c, p, t, own = self.make(99, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.assertEqual(self.slot_id(p), 374321)
            self.step(a, c, 500)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 3000)
            self.assertFalse(t.has_buff(374111, c()))
            self.assert_clean(p, c)

            a, c, p, t, own = self.make(99, 10)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 600)
            self.assertEqual(self.slot_id(p), 374411)
            self.assertIsNotNone(p.borrowed)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 4000)
            self.assertFalse(t.has_buff(374111, c()))
            self.assert_clean(p, c)

    # --- 100 Black Panther ---
    def test_100_panther_ulti_and_r_aim_steer(self):
        with self._no_stat(), self._vis():
            a, c, p, t, own = self.make(100, 2)
            self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
            self.step(a, c, 4600)
            self.assertTrue(t.has_buff(375309, c()))
            self.step(a, c, 2000)
            self.assert_clean(p, c)

            # R aim steer away from enemy -> 0 bomb hits
            a, c, p, t, own = self.make(100, 10)
            hits = []
            orig = TankActions.damage
            def track(s, raw, now, **kw):
                if s is p and kw.get('target') is t:
                    hits.append(float(raw))
                return orig(s, raw, now, **kw)
            with patch.object(TankActions, 'damage', track):
                self.assertTrue(self.cast(a, own, PLAYER[0] + 150))
                self.step(a, c, 60)
                self.aim(a, PLAYER[0], PLAYER[1] + 400)
                self.step(a, c, 3500)
            self.assertEqual(len(hits), 1)  # Dash hit only; bombs aimed south missed
            self.assert_clean(p, c)


if __name__ == '__main__':
    unittest.main()
