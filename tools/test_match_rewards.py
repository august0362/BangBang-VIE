"""Comprehensive unit tests for Xu khóa rewards, entertainment fix, and Ranked BUG-1."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import shutil
import sqlite3
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'server'
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from bangbang.gameplay.modes.entertainment import rewards as ent_rewards
from bangbang.persistence import storage
from bangbang.services import (
    admin_perks,
    bot_setup_service,
    cosmetic_shop_service as shop,
    crystal_service,
    inventory_service as inventory,
    match_rewards,
    pve_progress,
    quest_service,
    quest_templates,
    ranked_service,
    world_boss_service,
)

VN_TZ = timezone(timedelta(hours=7))


def _unpack_s1039(packet: tuple[int, bytes]) -> tuple[int, int, tuple[int, ...]]:
    mid, body = packet
    assert mid == 1039, f'Expected S1039, got {mid}'
    flow, reason, *curr = struct.unpack('<HH6i', body)
    return flow, reason, tuple(curr)


def _unpack_s1104_currencies(packet: tuple[int, bytes]) -> tuple[int, int, int, int, int]:
    mid, body = packet
    assert mid == 1104, f'Expected S1104, got {mid}'
    kind, cash, gift, golden, glory = struct.unpack_from('<I4i', body, 0)
    return kind, cash, gift, golden, glory


class FakeActor:
    def __init__(self, obj_id: int, acct_id: int, camp: int, *, human: bool = True, tank_id: int = 10000019):
        self.id = obj_id
        self.camp = camp
        self.info = {
            'acct_id': acct_id,
            'tank_id': tank_id,
            'tank_level': 1,
            'name': f'Player{acct_id}',
            'human': human,
        }


class FakeArena:
    def __init__(
        self,
        *,
        map_id: int = 19,
        winner: int = 1,
        stats: dict | None = None,
        actors: dict | None = None,
        ent_mode: str | None = None,
        scores: dict | None = None,
    ):
        self.scene_id = 1001
        self.geometry = types.SimpleNamespace(id=map_id)
        self.actors = actors or {
            1: FakeActor(1, 30000791, 1, human=True),
            2: FakeActor(2, 88888888, 1, human=False),
            3: FakeActor(3, 88888889, 2, human=False),
        }
        self.player = self.actors[1]
        self.entertainment_mode = ent_mode
        default_stats = {
            1: [1, 5, 0, 2, 0, 0, 5000, 0, 0, 0, 0, 0, 0, 1000, 0, 0, 0, 0, 100, 1, 0],
            2: [3, 1, 0, 1, 0, 0, 1000, 0, 0, 0, 0, 0, 0, 2000, 0, 0, 0, 0, 50, 2, 0],
            3: [5, 1, 0, 0, 0, 0, 1200, 0, 0, 0, 0, 0, 0, 4000, 0, 0, 0, 0, 30, 3, 0],
        }
        self.pk = {
            'finished': True,
            'winner': winner,
            'elapsed': 120,
            'scores': scores or {1: 25, 2: 10},
            'stats': stats if stats is not None else default_stats,
        }


class MatchRewardsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='bb-rewards-test-'))
        self.db_path = self.tmp / 'bangbang.sqlite3'
        source = ROOT / 'data' / 'bangbang.sqlite3'
        shutil.copy2(source, self.db_path)
        self.env = patch.dict('os.environ', {'BB_DATABASE': str(self.db_path)})
        self.env.start()
        storage._resolved_database.cache_clear()
        self.pid = 777001
        self._seed_profile(self.pid, username='rw_tester', currency=[0, 5000, 2000, 0, 0, 0])

    def tearDown(self):
        storage.close_cached_connections()
        self.env.stop()
        storage._resolved_database.cache_clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_profile(self, pid: int, username: str, currency: list[int], *, level: int = 1, exp: int = 0):
        state = {
            'char_id': pid,
            'char_uuid': f'multiplayer-char-{pid}',
            'name': username,
            'level': level,
            'exp': exp,
            'tank_id': 10000019,
            'tank_level': 1,
            'tank_ext': 0,
            'avatar': 0,
            'decorate_id': 0,
            'halo_id': 0,
            'vip_level': 0,
            'room': {'room_id': 1001, 'map_id': 19, 'mode_key': 'pk_robo', 'ranked': False, 'camp': 1},
            'battle': {'match_uuid': 'm-init', 'match_started_at': 1700000000},
        }
        with storage.connection(write=True) as db:
            db.execute('INSERT OR IGNORE INTO users VALUES(?,?,?,?)',
                       (username, 's', 'p', 1700000000))
            db.execute('INSERT OR REPLACE INTO worlds(profile_id,state,arena,updated_ms) VALUES(?,?,NULL,0)',
                       (pid, json.dumps(state)))
            db.execute('INSERT OR REPLACE INTO characters(profile_id,username) VALUES(?,?)',
                       (pid, username))
            db.execute('INSERT OR REPLACE INTO settings(name,value) VALUES(?,?)',
                       (storage.setting_key(shop.PROFILE, pid),
                        json.dumps({'avatar': 0, 'decorate': 0, 'currency': list(currency)})))
            db.execute('INSERT OR REPLACE INTO settings(name,value) VALUES(?,?)',
                       (storage.setting_key(inventory.SETTING, pid),
                        json.dumps({'2': [], '3': [], '4': [], '5': [], '6': [], '7': [], '9': [], '10': []})))
        return state

    def _wallet(self, pid: int | None = None) -> list[int]:
        pid = self.pid if pid is None else pid
        with storage.connection() as db, storage.for_profile(pid):
            return list(shop._get(db, shop.PROFILE)['currency'])

    def _world(self, pid: int | None = None) -> dict:
        pid = self.pid if pid is None else pid
        with storage.connection() as db:
            return json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (pid,)).fetchone()[0])

    def test_bug1_ranked_prepare_room_never_rolls_entertainment(self):
        rng = random.Random(42)
        state = self._world()
        state['room'] = None
        state['battle'] = None
        state['tank_selection'] = None
        with storage.connection() as db, storage.for_profile(self.pid):
            for _ in range(200):
                state['room'] = None
                ok = ranked_service.prepare_room(state, db, rng=rng)
                self.assertTrue(ok)
                self.assertNotIn(state['room']['map_id'], (80, 81, 130))
                self.assertIn(state['room']['mode_key'], bot_setup_service.PVP_MULTIPLAYER_MODES)

    def test_normal_match_win_mvp_first_win_draw_loss_and_idempotency(self):
        day1 = int(datetime(2026, 12, 27, 10, 0, tzinfo=VN_TZ).timestamp() * 1000)
        day2 = int(datetime(2026, 12, 28, 10, 0, tzinfo=VN_TZ).timestamp() * 1000)

        # 1) Normal win, MVP, First Win of Day: 150 + 50 + 300 = 500 Xu khóa, 500 Bạc, 100 EXP
        state = self._world()
        arena = FakeArena(winner=1, actors={
            1: FakeActor(1, self.pid, 1),
            2: FakeActor(2, 88888888, 1, human=False),
            3: FakeActor(3, 88888889, 2, human=False),
        })
        with storage.connection(write=True) as db:
            rw1, pkts1 = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-win-1', 'outcome': 'win', 'ranked': False, 'map_id': 19},
                player=arena.actors[1], now_ms=day1,
            )
            # Duplicate call must be idempotent
            rw_dup, pkts_dup = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-win-1', 'outcome': 'win', 'ranked': False, 'map_id': 19},
                player=arena.actors[1], now_ms=day1,
            )
        self.assertEqual(rw1['xu_khoa'], 500)
        self.assertEqual(rw1['golden'], 500)
        self.assertEqual(rw1['exp'], 100)
        self.assertTrue(rw1['is_mvp'])
        self.assertTrue(rw1['is_first_win'])
        self.assertEqual(rw_dup, rw1)
        self.assertEqual(pkts_dup, [])
        self.assertEqual(len(pkts1), 1)
        _, _, curr = _unpack_s1039(pkts1[0])
        self.assertEqual(curr[1], 5500)
        self.assertEqual(curr[2], 2500)
        self.assertEqual(self._wallet()[1:3], [5500, 2500])

        # 2) Same VN day, second win, NOT MVP: 150 Xu khóa only (no first-win, no MVP)
        non_mvp_arena = FakeArena(winner=1, actors={
            1: FakeActor(1, self.pid, 1),
            2: FakeActor(2, 88888888, 1, human=False),
            3: FakeActor(3, 88888889, 2, human=False),
        }, stats={
            1: [5, 0, 0, 0, 0, 0, 100, 0, 0, 0, 0, 0, 0, 4000, 0, 0, 0, 0, 10, 2, 0],
            2: [0, 10, 0, 2, 0, 0, 9000, 0, 0, 0, 0, 0, 0, 500, 0, 0, 0, 0, 200, 1, 0],
            3: [10, 5, 0, 0, 0, 0, 3000, 0, 0, 0, 0, 0, 0, 9000, 0, 0, 0, 0, 50, 3, 0],
        })
        with storage.connection(write=True) as db:
            rw2, _ = match_rewards.grant_match_reward(
                db, state, non_mvp_arena, {'match_uuid': 'm-win-2', 'outcome': 'win', 'ranked': False, 'map_id': 19},
                player=non_mvp_arena.actors[1], now_ms=day1 + 3600_000,
            )
        self.assertEqual(rw2['xu_khoa'], 150)
        self.assertFalse(rw2['is_mvp'])
        self.assertFalse(rw2['is_first_win'])
        self.assertEqual(self._wallet()[2], 2650)

        # 3) Draw: 100 Xu khóa, 300 Bạc, 60 EXP
        with storage.connection(write=True) as db:
            rwd, _ = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-draw-1', 'outcome': 'draw', 'ranked': False, 'map_id': 7},
                player=arena.actors[1], now_ms=day1 + 7200_000,
            )
        self.assertEqual((rwd['xu_khoa'], rwd['golden'], rwd['exp']), (100, 300, 60))

        # 4) Loss: 60 Xu khóa, 200 Bạc, 40 EXP
        with storage.connection(write=True) as db:
            rwl, _ = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-loss-1', 'outcome': 'loss', 'ranked': False, 'map_id': 12},
                player=arena.actors[1], now_ms=day1 + 9000_000,
            )
        self.assertEqual((rwl['xu_khoa'], rwl['golden'], rwl['exp']), (60, 200, 40))

        # 5) Next VN day Ranked win + MVP + First Win: 250 + 50 + 300 = 600 Xu khóa
        with storage.connection(write=True) as db:
            rwr, _ = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-rank-win', 'outcome': 'win', 'ranked': True, 'map_id': 19},
                player=arena.actors[1], now_ms=day2,
            )
            rwr_draw, _ = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-rank-draw', 'outcome': 'draw', 'ranked': True, 'map_id': 19},
                player=arena.actors[1], now_ms=day2 + 1000,
            )
            rwr_loss, _ = match_rewards.grant_match_reward(
                db, state, arena, {'match_uuid': 'm-rank-loss', 'outcome': 'loss', 'ranked': True, 'map_id': 19},
                player=arena.actors[1], now_ms=day2 + 2000,
            )
        self.assertEqual(rwr['xu_khoa'], 600)
        self.assertEqual(rwr_draw['xu_khoa'], 150)
        self.assertEqual(rwr_loss['xu_khoa'], 100)

    def test_max_int_cap_and_admin_masking(self):
        cap_pid = 777002
        self._seed_profile(cap_pid, username='cap_tester', currency=[0, match_rewards.MAX_INT - 50, match_rewards.MAX_INT - 10, 0, 0, 0])
        with storage.connection(write=True) as db:
            updated, pkts = match_rewards.credit_wallet(db, cap_pid, xu_khoa=500, golden=500)
        self.assertEqual(updated[1], match_rewards.MAX_INT)
        self.assertEqual(updated[2], match_rewards.MAX_INT)
        _, _, curr = _unpack_s1039(pkts[0])
        self.assertEqual(curr[1:3], (match_rewards.MAX_INT, match_rewards.MAX_INT))

        # Admin wallet raw value updates without persisting 999_999_999, while S1039 carries masked value
        with storage.connection() as db:
            adm_name = admin_perks.admin_username(db)
            row = db.execute('SELECT profile_id FROM characters WHERE username=?', (adm_name,)).fetchone()
        if row is not None:
            adm_id = int(row[0])
            before = self._wallet(adm_id)
            with storage.connection(write=True) as db:
                updated_adm, pkts_adm = match_rewards.credit_wallet(db, adm_id, xu_khoa=150)
            self.assertEqual(updated_adm[2], before[2] + 150)
            self.assertEqual(self._wallet(adm_id)[2], before[2] + 150)
            _, _, adm_disp = _unpack_s1039(pkts_adm[0])
            self.assertEqual(adm_disp[:3], (admin_perks.FULL_WALLET,) * 3)

    def test_entertainment_rewards_credit_xu_khoa_not_dead_gold(self):
        state = self._world()
        state['room'] = {'entertainment_mode': 'happy', 'map_id': 80, 'ranked': False}
        arena = FakeArena(map_id=80, ent_mode='happy')
        out_pkts: list[tuple[int, bytes]] = []
        with storage.connection(write=True) as db:
            rw = ent_rewards.grant_match_rewards(
                db, state, arena,
                {'match_uuid': 'ent-happy-1', 'outcome': 'win', 'placement': 1},
                packets_out=out_pkts,
            )
            rw_dup = ent_rewards.grant_match_rewards(
                db, state, arena,
                {'match_uuid': 'ent-happy-1', 'outcome': 'win', 'placement': 1},
                packets_out=out_pkts,
            )
        self.assertEqual(rw['xu_khoa'], 160)
        self.assertNotIn('gold', state)
        self.assertEqual(self._wallet()[2], 2160)
        self.assertEqual(rw_dup, rw)
        mids = [p[0] for p in out_pkts]
        self.assertIn(1039, mids)
        self.assertIn(1100, mids)
        s1039 = next(p for p in out_pkts if p[0] == 1039)
        self.assertEqual(_unpack_s1039(s1039)[2][2], 2160)

        # Clone loss: 60 Xu khóa
        clone_out: list[tuple[int, bytes]] = []
        state2 = self._world()
        state2['room'] = {'entertainment_mode': 'clone', 'map_id': 19, 'ranked': False}
        arena2 = FakeArena(map_id=19, ent_mode='clone')
        with storage.connection(write=True) as db:
            rw2 = ent_rewards.grant_match_rewards(
                db, state2, arena2,
                {'match_uuid': 'ent-clone-loss', 'outcome': 'loss', 'placement': 2},
                packets_out=clone_out,
            )
        self.assertEqual(rw2['xu_khoa'], 60)
        self.assertEqual(self._wallet()[2], 2220)

    def test_pve_clear_grants_xu_khoa_and_s1104(self):
        pkt_win = pve_progress.reward_packet(True, {'battle': {'pve_reward': {'version': 3, 'second_pet': False}}})
        pkt_loss = pve_progress.reward_packet(False, {'battle': {'pve_reward': {'version': 3, 'second_pet': False}}})
        self.assertEqual(_unpack_s1104_currencies(pkt_win), (1, 0, 120, 0, 0))
        self.assertEqual(_unpack_s1104_currencies(pkt_loss), (1, 0, 0, 0, 0))

        with storage.connection(write=True) as db:
            rw1, pkts1 = match_rewards.grant_pve_reward(db, self.pid, 'pve-run-1')
            rw2, pkts2 = match_rewards.grant_pve_reward(db, self.pid, 'pve-run-1')
        self.assertEqual(rw1['xu_khoa'], 120)
        self.assertEqual(rw2, rw1)
        self.assertEqual(pkts2, [])
        self.assertEqual(_unpack_s1039(pkts1[0])[2][2], 2120)
        self.assertEqual(self._wallet()[2], 2120)

    def test_world_boss_deliver_grants_xu_khoa(self):
        with storage.connection(write=True) as db, storage.for_profile(self.pid):
            world_boss_service.schema(db)
            db.execute('INSERT INTO world_boss_rounds(id,start_ms,end_ms,hp,closed_ms,next_ms) VALUES(999,1,2,0,2,3)')
            db.execute('INSERT INTO world_boss_scores(round_id,profile_id,uuid,name,damage,attained) VALUES(999,?,?,?,?,1)',
                       (self.pid, f'multiplayer-char-{self.pid}', 'rw_tester', 1000))
            db.execute('INSERT INTO world_boss_rewards(round_id,profile_id,delivered) VALUES(999,?,0)', (self.pid,))
            pkts = world_boss_service.deliver(db)
            pkts_dup = world_boss_service.deliver(db)
        self.assertEqual(pkts_dup, [])
        s1039 = [p for p in pkts if p[0] == 1039]
        self.assertEqual(len(s1039), 1)
        self.assertEqual(_unpack_s1039(s1039[0])[2][2], 2200)
        self.assertEqual(self._wallet()[2], 2200)

    def test_daily_quest_and_achievement_grant_xu_khoa_with_s1039(self):
        now_ts = int(datetime(2026, 12, 27, 12, 0, tzinfo=VN_TZ).timestamp())
        day_key = quest_templates.today_key(now_ts)
        state = self._world()
        with storage.connection(write=True) as db:
            quest_service.ensure_schema(db)
            cat = quest_templates.load_catalog(db)
            daily_q = next(q for q in cat.quests.values() if q.raw_type == 1 and q.is_active_at(now_ts) and q.pre_quest_id is None)
            ach = next(a for a in cat.achievements.values() if a.supported and a.score > 0)

            # Force completion in progress tables
            db.execute(
                'INSERT OR REPLACE INTO quest_progress_v1(profile_id,quest_id,cycle_key,state,progress,target,updated_at,completed_at) '
                "VALUES(?,?,?,'completed',1,1,?,?)",
                (self.pid, daily_q.quest_id, f'daily:{day_key}', now_ts, now_ts),
            )
            db.execute(
                'INSERT OR REPLACE INTO achievement_progress_v1(profile_id,achievement_id,progress,target,completed_at,honor_id) '
                'VALUES(?,?,1,1,?,?)',
                (self.pid, ach.achievement_id, now_ts, ach.honor_id),
            )
            # Ensure snapshot sync preserves completed state for our test
            snap = quest_service.get_snapshot(db, self.pid, state=state, category='daily', now=now_ts, sync=False)
            listed = next(q for q in snap['quests'] if q['id'] == daily_q.quest_id)
            self.assertTrue(any(r['kind'] == 'currency' and r['id'] == 'gift' and r['qty'] == 50 for r in listed['rw']))

            # Claim via direct state without recomputing away our synthetic completion
            with patch.object(quest_service, 'sync_account_snapshots', lambda *a, **k: None):
                res_q = quest_service.claim_quest(db, state, daily_q.quest_id, profile_id=self.pid, now=now_ts)
                res_q_dup = quest_service.claim_quest(db, state, daily_q.quest_id, profile_id=self.pid, now=now_ts)
                res_a = quest_service.claim_achievement(db, state, ach.achievement_id, profile_id=self.pid, now=now_ts)
                res_a_dup = quest_service.claim_achievement(db, state, ach.achievement_id, profile_id=self.pid, now=now_ts)

        self.assertFalse(res_q['already_claimed'])
        self.assertTrue(res_q_dup['already_claimed'])
        self.assertFalse(res_a['already_claimed'])
        self.assertTrue(res_a_dup['already_claimed'])
        self.assertTrue(any(p[0] == 1039 for p in res_q['packets']))
        self.assertTrue(any(p[0] == 1039 for p in res_a['packets']))
        expected_gift = 2000 + 50 + ach.score * 10
        self.assertEqual(res_a['xu_khoa_granted'], ach.score * 10)
        self.assertEqual(self._wallet()[2], expected_gift)

    def test_tank_test_and_forfeit_grant_zero_rewards(self):
        before_wallet = self._wallet()
        before_world = self._world()

        # 1) Normal match with tank_test=True (arena attr or room flag or mode_key)
        arena_test = FakeArena(winner=1, actors={
            1: FakeActor(1, self.pid, 1),
            2: FakeActor(2, 88888888, 2, human=False),
        })
        arena_test.tank_test = True
        state_test = self._world()
        with storage.connection(write=True) as db:
            rw, pkts = match_rewards.grant_match_reward(
                db, state_test, arena_test,
                {'match_uuid': 'm-test-1', 'outcome': 'win', 'ranked': False, 'map_id': 7},
                player=arena_test.actors[1],
            )
        self.assertIsNone(rw)
        self.assertEqual(pkts, [])

        state_room_test = self._world()
        state_room_test['room'] = {'mode': 'test_desert', 'map_id': 7, 'tank_test': True}
        arena_room_test = FakeArena(winner=1, actors={1: FakeActor(1, self.pid, 1)})
        with storage.connection(write=True) as db:
            rw, pkts = match_rewards.grant_match_reward(
                db, state_room_test, arena_room_test,
                {'match_uuid': 'm-test-2', 'outcome': 'win', 'ranked': False, 'map_id': 7},
                player=arena_room_test.actors[1],
            )
        self.assertIsNone(rw)
        self.assertEqual(pkts, [])

        # 2) Forfeit (summary['forfeit'] or battle['forfeit']) in normal & ranked
        arena_ok = FakeArena(winner=2, actors={1: FakeActor(1, self.pid, 1)})
        state_ff1 = self._world()
        with storage.connection(write=True) as db:
            rw, pkts = match_rewards.grant_match_reward(
                db, state_ff1, arena_ok,
                {'match_uuid': 'm-ff-1', 'outcome': 'loss', 'ranked': True, 'forfeit': True, 'map_id': 19},
                player=arena_ok.actors[1],
            )
        self.assertIsNone(rw)
        self.assertEqual(pkts, [])

        state_ff2 = self._world()
        state_ff2['battle'] = {'match_uuid': 'm-ff-2', 'forfeit': True}
        with storage.connection(write=True) as db:
            rw, pkts = match_rewards.grant_match_reward(
                db, state_ff2, arena_ok,
                {'match_uuid': 'm-ff-2', 'outcome': 'loss', 'ranked': False, 'map_id': 19},
                player=arena_ok.actors[1],
            )
        self.assertIsNone(rw)
        self.assertEqual(pkts, [])

        # 3) Entertainment forfeit & tank_test grant zero currency, EXP, or items
        ent_out: list[tuple[int, bytes]] = []
        state_ent_ff = self._world()
        state_ent_ff['room'] = {'entertainment_mode': 'happy', 'map_id': 80, 'ranked': False}
        arena_ent = FakeArena(map_id=80, ent_mode='happy')
        with storage.connection(write=True) as db:
            rw_ent_ff = ent_rewards.grant_match_rewards(
                db, state_ent_ff, arena_ent,
                {'match_uuid': 'ent-ff-1', 'outcome': 'loss', 'placement': 6, 'forfeit': True},
                packets_out=ent_out,
            )
        self.assertIsNone(rw_ent_ff)
        self.assertEqual(ent_out, [])

        state_ent_test = self._world()
        state_ent_test['room'] = {'entertainment_mode': 'clone', 'map_id': 19, 'tank_test': True}
        with storage.connection(write=True) as db:
            rw_ent_test = ent_rewards.grant_match_rewards(
                db, state_ent_test, arena_ent,
                {'match_uuid': 'ent-test-1', 'outcome': 'win', 'placement': 1},
                packets_out=ent_out,
            )
        self.assertIsNone(rw_ent_test)
        self.assertEqual(ent_out, [])

        self.assertEqual(self._wallet(), before_wallet)
        self.assertEqual(self._world().get('exp', 0), before_world.get('exp', 0))

    def test_ranked_checkpoint_commits_and_returns_s1039(self):
        state = self._world()
        state['battle'] = {'match_uuid': 'ckpt-pvp-1', 'match_started_at': int(datetime(2026, 12, 27, 9, 0, tzinfo=VN_TZ).timestamp())}
        arena = FakeArena(winner=1, actors={
            1: FakeActor(1, self.pid, 1),
            2: FakeActor(2, 88888888, 1, human=False),
            3: FakeActor(3, 88888889, 2, human=False),
        })
        now = datetime(2026, 12, 27, 9, 5, tzinfo=VN_TZ).timestamp()
        with storage.connection() as db, storage.for_profile(self.pid):
            pkts = ranked_service.checkpoint(state, arena, b'snap', db, now=now)
        self.assertTrue(state['battle']['completed_recorded'])
        self.assertNotIn('_reward_packets', state['battle'])
        self.assertEqual(len(pkts), 1)
        self.assertEqual(_unpack_s1039(pkts[0])[2][2], 2500)
        self.assertEqual(self._wallet()[2], 2500)
        self.assertEqual(state['exp'], 100)
        self.assertEqual(self._world()['exp'], 100)


if __name__ == '__main__':
    unittest.main(verbosity=2)
