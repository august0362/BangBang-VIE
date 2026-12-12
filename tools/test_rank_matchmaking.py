"""Rank pairing and concurrent room admission through the RoomHub entry points."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.services import ranked_service
from bangbang.services.room_service import RoomError, RoomHub

ROOM = {'map_id': 7, 'mode': 2, 'mode_key': 'occupy_desert', 'team_size': 1}


class RankMatchmakingTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.wall = ranked_service.ANCHOR
        self.hub = RoomHub(clock=lambda: self.now, wall_clock=lambda: self.wall)
        self.sessions = {}

    def register(self, account, elo=1000, *, queue=True):
        current = ranked_service.season_number(self.wall)
        self.sessions[account] = self.hub.register(
            account, {'name': f'Player {account}'},
            {'state': {'elo': elo, 'season_id': current}},
        )
        if queue:
            self.hub.open_rank_party(account, self.sessions[account], team_size=1)
            self.hub.enqueue_rank(account, self.sessions[account])
            self.now += 1

    def pairs(self):
        return {frozenset(group['account_ids']) for group in self.hub.claim_rank_groups()}

    def simultaneous(self, accounts, action):
        barrier = threading.Barrier(len(accounts))

        def attempt(account):
            barrier.wait(timeout=5)
            return action(account)

        with ThreadPoolExecutor(max_workers=len(accounts)) as pool:
            return list(pool.map(attempt, accounts))

    def party(self, accounts, elo=1000, *, team_size=5):
        for account in accounts:
            self.register(account, elo, queue=False)
        owner, *guests = accounts
        room = self.hub.open_rank_party(owner, self.sessions[owner], team_size=team_size)
        for guest in guests:
            self.hub.join(guest, self.sessions[guest], room['code'])
        return room

    def test_rank_waits_for_two_full_teams_and_keeps_teammates_together(self):
        first = self.party([1, 2, 3, 4])
        with self.assertRaisesRegex(RoomError, '5 người'):
            self.hub.enqueue_rank(1, self.sessions[1])
        self.register(5, queue=False)
        self.hub.join(5, self.sessions[5], first['code'])
        with self.assertRaisesRegex(RoomError, 'chủ phòng'):
            self.hub.enqueue_rank(5, self.sessions[5])
        self.hub.enqueue_rank(1, self.sessions[1])
        self.assertTrue(self.hub.snapshot(5, self.sessions[5])['queue']['active'])
        self.assertEqual(self.pairs(), set())
        self.party([6, 7, 8], team_size=3)
        self.hub.enqueue_rank(6, self.sessions[6])
        self.assertEqual(self.pairs(), set())
        self.party([11, 12, 13, 14, 15], elo=1025)
        self.hub.enqueue_rank(11, self.sessions[11])
        group, = self.hub.claim_rank_groups()
        match = self.hub.create_ranked(group['reservation_id'])
        self.assertEqual(match['phase'], 'selecting')
        self.assertEqual(match['bot_count'], 0)
        self.assertEqual(match['team_size'], 5)
        for camp, accounts in ((1, range(1, 6)), (2, range(11, 16))):
            self.assertEqual({seat['account_id'] for seat in match['seats']
                              if seat['kind'] == 'human' and seat['camp'] == camp}, set(accounts))

    def test_last_rank_party_slot_has_one_winner_and_no_opposing_seats(self):
        room = self.party([1, 2, 3, 4])
        for account in (5, 6):
            self.register(account, queue=False)

        def join(account):
            try:
                return self.hub.join(account, self.sessions[account], room['code'])['human_count']
            except RoomError as error:
                return error.code

        self.assertCountEqual(self.simultaneous((5, 6), join), [5, 'room_full'])
        self.assertTrue(all(member['camp'] == 1 for member in self.hub.room_for(1)['members']))

    def test_disconnect_invalidates_reservation_and_requeues_other_team(self):
        own = self.party([1, 2, 3], team_size=3)
        opponent = self.party([4, 5, 6], team_size=3)
        self.hub.enqueue_rank(1, self.sessions[1])
        self.hub.enqueue_rank(4, self.sessions[4])
        group, = self.hub.claim_rank_groups()
        self.hub.unregister(2, self.sessions[2])
        with self.assertRaisesRegex(RoomError, 'đã thay đổi'):
            self.hub.create_ranked(group['reservation_id'])
        self.assertFalse(self.hub.snapshot(3, self.sessions[3])['queue']['active'])
        self.assertTrue(self.hub.snapshot(5, self.sessions[5])['queue']['active'])
        self.assertEqual(self.hub.room_for(1)['room_id'], own['room_id'])
        self.assertEqual(self.hub.room_for(4)['room_id'], opponent['room_id'])

    def test_prefers_same_division_to_adjacent_division(self):
        for account, elo in ((1, 1049), (2, 1050), (3, 1040)):
            self.register(account, elo)
        self.assertEqual(self.pairs(), {frozenset((1, 3))})
        self.assertEqual(self.hub.snapshot(2, self.sessions[2])['queue']['status'], 'waiting')

    def test_rejects_gap_above_limit_and_minimizes_total_gap(self):
        for account, elo in ((1, 1150), (2, 1000), (3, 1035), (4, 1010), (5, 1400)):
            self.register(account, elo)
        self.assertEqual(self.pairs(), {frozenset((2, 4))})

    def test_maximizes_eligible_pairs_before_picking_the_closest_single_pair(self):
        for account, elo in ((1, 1049), (2, 1050), (3, 1000), (4, 1099)):
            self.register(account, elo)
        self.assertEqual(self.pairs(), {frozenset((1, 3)), frozenset((2, 4))})

    def test_rating_limit_is_inclusive_and_resets_at_new_season(self):
        self.register(1, 1000)
        self.register(2, 1051)
        self.assertEqual(self.pairs(), set())
        self.wall += ranked_service.SEASON_SECONDS
        self.register(3, 1050)
        self.assertEqual(self.pairs(), {frozenset((1, 2))})
        self.assertTrue(self.hub.snapshot(3, self.sessions[3])['queue']['active'])

    def test_last_casual_slot_has_one_winner(self):
        for account in (1, 2, 3):
            self.register(account, queue=False)
        room = self.hub.create(1, self.sessions[1], ROOM)

        def join(account):
            try:
                return self.hub.join(account, self.sessions[account], room['code'])['human_count']
            except RoomError as error:
                return error.code

        self.assertCountEqual(self.simultaneous((2, 3), join), [2, 'room_full'])
        final = self.hub.room_for(1, self.sessions[1])
        self.assertEqual(len({seat['account_id'] for seat in final['seats'] if seat['kind'] == 'human'}), 2)

    def test_simultaneous_rank_claim_and_build_reserve_accounts_once(self):
        for account, elo in ((1, 1020), (2, 1021), (3, 1001)):
            self.register(account, elo)
        claimed = self.simultaneous((1, 2, 3), lambda account: self.hub.claim_rank_groups(
            account, self.sessions[account]))
        group, = [group for groups in claimed for group in groups]
        self.assertEqual(set(group['account_ids']), {1, 2})
        self.assertTrue(self.hub.snapshot(3, self.sessions[3])['queue']['active'])

        def build(_):
            try:
                return self.hub.create_ranked(group['reservation_id'])['human_count']
            except RoomError as error:
                return error.code

        self.assertCountEqual(self.simultaneous((1, 2), build), [2, 'reservation_expired'])
        self.assertFalse(self.hub.snapshot(1, self.sessions[1])['queue']['active'])
        self.assertTrue(self.hub.room_for(3, self.sessions[3])['rank_party'])

    def test_cancel_reservation_requeues_partner_and_invalidates_old_build(self):
        for account in (1, 2, 3):
            self.register(account)
        group, = self.hub.claim_rank_groups(1, self.sessions[1])
        self.assertTrue(self.hub.cancel_rank(1, self.sessions[1]))
        self.assertTrue(self.hub.snapshot(2, self.sessions[2])['queue']['active'])
        with self.assertRaisesRegex(RoomError, 'đã thay đổi'):
            self.hub.create_ranked(group['reservation_id'])
        self.assertEqual(self.pairs(), {frozenset((2, 3))})


if __name__ == '__main__':
    unittest.main()
