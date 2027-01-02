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
            self.hub.enqueue_solo(account, self.sessions[account], None, True)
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

    def party(self, accounts, elo=1000):
        for account in accounts:
            self.register(account, elo, queue=False)
        owner, *guests = accounts
        room = self.hub.open_rank_party(owner, self.sessions[owner])
        for guest in guests:
            self.hub.join(guest, self.sessions[guest], room['code'])
        return room

    def queue_maps(self, first, second):
        for account, mode in enumerate((first, second), 1):
            self.party([account])
            self.hub.enqueue_rank(account, self.sessions[account], team_size=1, mode=mode)

    def test_two_parties_pick_the_same_map(self):
        self.queue_maps('occupy_desert', 'occupy_desert')
        group, = self.hub.claim_rank_groups()
        self.assertEqual(self.hub.create_match(group['reservation_id'])['mode_key'], 'occupy_desert')

    def test_different_fixed_maps_do_not_meet(self):
        self.queue_maps('pk_maya', 'pk_robo')
        self.assertEqual(self.pairs(), set())

    def test_default_random_meets_fixed_pk_and_uses_that_map(self):
        self.queue_maps(None, 'pk_maya')
        self.assertEqual(self.hub.snapshot(1, self.sessions[1])['queue']['mode'], 'random_pk')
        group, = self.hub.claim_rank_groups()
        self.assertEqual(self.hub.create_match(group['reservation_id'])['mode_key'], 'pk_maya')

    def test_random_pk_does_not_enter_occupy(self):
        self.queue_maps('random_pk', 'occupy_desert')
        self.assertEqual(self.pairs(), set())

    def test_rank_waits_for_two_full_teams_and_keeps_teammates_together(self):
        first = self.party([1, 2, 3, 4])
        self.register(5, queue=False)
        self.hub.join(5, self.sessions[5], first['code'])
        with self.assertRaisesRegex(RoomError, 'chủ phòng'):
            self.hub.enqueue_rank(5, self.sessions[5], ranked_match=True)
        self.hub.enqueue_rank(1, self.sessions[1], ranked_match=True)
        self.assertTrue(self.hub.snapshot(5, self.sessions[5])['queue']['active'])
        self.assertEqual(self.pairs(), set())
        self.party([6, 7, 8])
        self.hub.enqueue_rank(6, self.sessions[6], ranked_match=True)
        self.assertEqual(self.pairs(), set())
        self.party([11, 12, 13, 14, 15], elo=1025)
        self.hub.enqueue_rank(11, self.sessions[11], ranked_match=True)
        group, = self.hub.claim_rank_groups()
        match = self.hub.create_match(group['reservation_id'])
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
        own = self.party([1, 2, 3, 4, 5])
        opponent = self.party([6, 7, 8, 9, 10])
        self.hub.enqueue_rank(1, self.sessions[1], ranked_match=True)
        self.hub.enqueue_rank(6, self.sessions[6], ranked_match=True)
        group, = self.hub.claim_rank_groups()
        self.hub.unregister(2, self.sessions[2])
        with self.assertRaisesRegex(RoomError, 'đã thay đổi'):
            self.hub.create_match(group['reservation_id'])
        self.assertFalse(self.hub.snapshot(3, self.sessions[3])['queue']['active'])
        self.assertTrue(self.hub.snapshot(7, self.sessions[7])['queue']['active'])
        self.assertEqual(self.hub.room_for(1)['room_id'], own['room_id'])
        self.assertEqual(self.hub.room_for(6)['room_id'], opponent['room_id'])

    def test_rating_limit_is_inclusive_and_resets_at_new_season(self):
        for account in range(1, 6):
            self.register(account, 1000)
        for account in range(6, 11):
            self.register(account, 1051)
        self.now = 10  # Nobody has waited yet: the gap is still the smallest.
        self.assertEqual(self.pairs(), set())
        self.wall += ranked_service.SEASON_SECONDS
        self.register(12, 1050)  # The first rating of the new season: everybody else starts again.
        self.assertEqual([len(match) for match in self.pairs()], [10])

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
        accounts = tuple(range(1, 12))
        for account in accounts:
            self.register(account)
        claimed = self.simultaneous(accounts, lambda account: self.hub.claim_rank_groups(
            account, self.sessions[account]))
        group, = [group for groups in claimed for group in groups]
        self.assertEqual(set(group['account_ids']), set(range(1, 11)))
        self.assertTrue(self.hub.snapshot(11, self.sessions[11])['queue']['active'])

        def build(_):
            try:
                return self.hub.create_match(group['reservation_id'])['human_count']
            except RoomError as error:
                return error.code

        self.assertCountEqual(self.simultaneous((1, 2), build), [10, 'reservation_expired'])
        self.assertFalse(self.hub.snapshot(1, self.sessions[1])['queue']['active'])


if __name__ == '__main__':
    unittest.main()
