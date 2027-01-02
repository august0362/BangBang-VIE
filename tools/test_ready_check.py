"""Ghép trận: bảng chấp nhận, ghép đội từ người lẻ và nhóm, chơi với bot thay vì chờ."""
from pathlib import Path
import random
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.services import ranked_service
from bangbang.services.room_service import (BOT_RETRY_SECONDS, BOT_WAIT_SECONDS, READY_CHECK_GRACE, READY_CHECK_SECONDS,
                                            RoomError, RoomHub, encode_reply, validate_request)

BOT_TANKS = (10000019, 10000003, 10000034, 10000042, 10000044)


class ReadyCheck(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.hub = self.new_hub()
        self.sessions = {}
        self.sequence = 0

    def new_hub(self):
        return RoomHub(clock=lambda: self.now, wall_clock=lambda: ranked_service.ANCHOR)

    def join(self, *accounts, elo=1000, ready_check=True):
        for account in accounts:
            self.sessions[account] = self.hub.register(
                account, {'name': f'P{account}'}, {'state': {'elo': elo, 'season_id': 1}})
            if ready_check:  # The page says so in its first request after every connection.
                self.ok(account, 'status', ready_check=True)

    def command(self, account, action, **fields):
        self.sequence += 1
        reply = self.hub.command(account, self.sessions[account], dict(
            v=1, request_id=f'r{self.sequence}', action=action, **fields))
        encode_reply(reply)
        return reply

    def ok(self, account, action, **fields):
        reply = self.command(account, action, **fields)
        self.assertTrue(reply['ok'], reply.get('error'))
        return reply

    def queue_of(self, account):
        return self.hub.snapshot(account, self.sessions[account])['queue']

    def solo(self, *accounts, size=1, ranked=False, **options):
        self.join(*accounts, **options)
        for account in accounts:
            self.ok(account, 'rank_queue', team_size=size, ranked=ranked)

    def party(self, *accounts, size=5, ranked=False, **options):
        self.join(*accounts, **options)
        code = self.ok(accounts[0], 'rank_party')['room']['code']
        for guest in accounts[1:]:
            self.ok(guest, 'join', code=code)
        self.ok(accounts[0], 'rank_queue', team_size=size, ranked=ranked)
        return code

    def accept_all(self, *accounts):
        ident = self.check(*accounts)
        for account in accounts:
            self.ok(account, 'rank_accept', check_id=ident)
        group, = self.hub.claim_rank_groups()
        return self.hub.create_match(group['reservation_id'])

    def camps(self, room):
        return [{seat['account_id'] for seat in room['seats'] if seat['kind'] == 'human' and seat['camp'] == camp}
                for camp in (1, 2)]

    def check(self, *accounts):
        """The found match as these players see it; nobody is let in before all accepted."""
        self.assertEqual(self.hub.claim_rank_groups(), [])
        ids = {self.queue_of(account)['check']['id'] for account in accounts}
        self.assertEqual(len(ids), 1)
        return ids.pop()

    def face(self, account):
        public = self.hub._peers[account]['public']
        return dict(name=public['name'], avatar_id=public['avatar_id'])

    def test_all_accept_then_tank_selection(self):
        self.solo(1, 2)
        ident = self.check(1, 2)
        view = self.queue_of(1)
        self.assertEqual((view['status'], view['active'], view['team_size']), ('reserved', True, 1))
        self.assertEqual(view['check'], dict(id=ident, accepted=False, seconds=10, remaining_ms=10000,
                                             teams=[[False], [False]],
                                             players=[[self.face(1)], [self.face(2)]]))
        self.ok(1, 'rank_accept', check_id=ident)
        self.ok(1, 'rank_accept', check_id=ident)
        self.assertEqual(self.queue_of(1)['check']['teams'], [[True], [False]])
        self.assertEqual(self.queue_of(2)['check']['teams'], [[False], [True]])
        self.assertEqual(self.hub.claim_rank_groups(), [])
        self.ok(2, 'rank_accept', check_id=ident)
        group, = self.hub.claim_rank_groups(2, self.sessions[2])
        self.assertEqual(self.hub.claim_rank_groups(1, self.sessions[1]), [])
        room = self.hub.create_match(group['reservation_id'])
        self.assertEqual((room['phase'], room['ranked'], room['team_size'], room['human_count']),
                         ('selecting', False, 1, 2))
        self.assertEqual(self.queue_of(1)['status'], 'idle')

    def test_create_match_refuses_an_unanswered_match(self):
        self.solo(1, 2)
        ident = self.check(1, 2)
        with self.assertRaisesRegex(RoomError, 'chấp nhận'):
            self.hub.create_match(ident)
        self.assertEqual(self.queue_of(1)['status'], 'reserved')

    def test_decline_removes_one_and_keeps_the_other_waiting_time(self):
        self.solo(1)
        self.now += 42
        self.solo(2)
        ident = self.check(1, 2)
        self.now += 3
        self.ok(2, 'rank_decline', check_id=ident)
        other, own = self.queue_of(1), self.queue_of(2)
        self.assertEqual((other['status'], other['waited_ms']), ('waiting', 45000))
        self.assertEqual({k: other['notice'][k] for k in ('code', 'who', 'requeued')},
                         dict(code='declined', who='other', requeued=True))
        self.assertEqual((own['status'], own['notice']['who'], own['notice']['requeued']), ('idle', 'you', False))
        late = self.command(1, 'rank_accept', check_id=ident)
        self.assertEqual((late['ok'], late['error']['code']), (False, 'check_expired'))
        # A new opponent still works, and the old message is gone.
        self.solo(3)
        self.check(1, 3)
        self.assertNotIn('notice', self.queue_of(1))

    def test_no_answer_counts_as_leaving_after_the_grace(self):
        self.solo(1, 2)
        ident = self.check(1, 2)
        self.ok(1, 'rank_accept', check_id=ident)
        self.now += READY_CHECK_SECONDS + READY_CHECK_GRACE - .1
        self.assertEqual(self.queue_of(1)['check']['remaining_ms'], 0)
        self.now += .1
        self.assertEqual(self.queue_of(1)['status'], 'waiting')
        self.assertEqual(self.queue_of(1)['notice']['code'], 'timeout')
        self.assertEqual(self.queue_of(2)['status'], 'idle')
        self.assertEqual(self.queue_of(2)['notice']['who'], 'you')

    def test_nobody_answers(self):
        self.solo(1, 2)
        self.check(1, 2)
        self.now += 60
        self.assertEqual([self.queue_of(a)['status'] for a in (1, 2)], ['idle', 'idle'])
        self.assertEqual(self.hub.claim_rank_groups(), [])

    def test_closed_browser_ends_the_check_at_once(self):
        self.solo(1, 2)
        self.check(1, 2)
        self.hub.unregister(2, self.sessions[2])
        self.assertEqual(self.queue_of(1)['status'], 'waiting')
        self.assertEqual(self.queue_of(1)['notice']['code'], 'left')
        self.join(2)
        self.assertEqual(self.queue_of(2)['status'], 'idle')
        self.assertNotIn('notice', self.queue_of(2))

    def test_disconnect_after_everyone_accepted_but_before_the_room(self):
        self.solo(1, 2)
        ident = self.check(1, 2)
        for account in (1, 2):
            self.ok(account, 'rank_accept', check_id=ident)
        group, = self.hub.claim_rank_groups(1, self.sessions[1])
        self.hub.unregister(2, self.sessions[2])
        with self.assertRaises(RoomError):
            self.hub.create_match(group['reservation_id'])
        self.assertFalse(self.hub.release_rank_group(group['reservation_id']))
        self.assertEqual(self.queue_of(1)['status'], 'waiting')

    def test_cancel_during_the_check_is_a_decline(self):
        self.solo(1, 2)
        self.check(1, 2)
        self.ok(1, 'rank_cancel')
        self.assertEqual((self.queue_of(1)['status'], self.queue_of(2)['status']), ('idle', 'waiting'))
        self.assertEqual(self.queue_of(2)['notice']['code'], 'declined')

    def test_one_party_member_takes_the_whole_party_out(self):
        self.party(1, 2, size=3)
        self.solo(3, size=3)
        self.now += 5
        self.party(4, 5, 6, size=3)
        ident = self.check(1, 2, 3, 4, 5, 6)
        self.ok(1, 'rank_accept', check_id=ident)
        self.assertEqual(self.queue_of(3)['check']['teams'], [[False, True, False], [False] * 3])
        self.assertEqual(self.queue_of(5)['check']['teams'], [[False] * 3, [True, False, False]])
        self.assertEqual(self.queue_of(5)['check']['players'][0][0], self.face(5))
        self.ok(2, 'rank_decline', check_id=ident)
        self.assertEqual([self.queue_of(a)['status'] for a in (1, 2, 3, 4, 5, 6)],
                         ['idle', 'idle', 'waiting', 'waiting', 'waiting', 'waiting'])
        self.assertEqual([self.queue_of(a)['notice']['who'] for a in (1, 2, 3, 6)],
                         ['party', 'you', 'other', 'other'])
        # The party itself stays together and may queue again.
        self.assertEqual(self.hub.room_for(1)['human_count'], 2)
        self.ok(1, 'rank_queue', team_size=3)
        self.check(1, 2, 3, 4, 5, 6)

    def test_party_is_told_when_a_member_leaves_or_the_captain_cancels(self):
        code = self.party(1, 2, 3)
        self.assertEqual(self.command(2, 'rank_cancel')['error']['code'], 'owner_required')
        self.join(9)
        self.assertEqual(self.command(9, 'join', code=code)['error']['code'], 'rank_party_queued')
        self.ok(1, 'rank_cancel')
        self.assertEqual(self.queue_of(2)['notice']['code'], 'cancelled')
        self.ok(9, 'join', code=code)
        self.ok(1, 'rank_queue')
        self.ok(3, 'leave')
        self.assertEqual(self.queue_of(1)['status'], 'idle')
        self.assertEqual(self.queue_of(1)['notice']['code'], 'left')

    def test_old_page_joins_without_answering(self):
        self.solo(1)
        self.solo(2, ready_check=False)
        ident = self.check(1, 2)
        self.assertEqual(self.queue_of(1)['check']['teams'], [[False], [True]])
        self.ok(1, 'rank_accept', check_id=ident)
        self.assertEqual(len(self.hub.claim_rank_groups()), 1)

    def test_server_restart_forgets_the_check_and_players_can_queue_again(self):
        self.solo(1, 2)
        ident = self.check(1, 2)
        self.hub = self.new_hub()
        self.join(1, 2)
        for account in (1, 2):
            self.assertEqual(self.queue_of(account)['status'], 'idle')
            self.assertEqual(self.command(account, 'rank_accept', check_id=ident)['error']['code'], 'check_expired')
            self.ok(account, 'rank_queue', team_size=1)
        self.check(1, 2)

    def test_ten_lone_players_and_mixed_parties_fill_5v5(self):
        self.solo(*range(1, 10), size=5)
        self.assertEqual(self.hub.claim_rank_groups(), [])
        self.assertEqual(self.queue_of(1)['searching'], {1: 0, 3: 0, 5: 9})
        self.solo(10, size=5)
        ident = self.check(*range(1, 11))
        for account in range(1, 11):
            self.ok(account, 'rank_accept', check_id=ident)
        group, = self.hub.claim_rank_groups()
        room = self.hub.create_match(group['reservation_id'])
        self.assertEqual([seat['account_id'] > 0 for seat in room['seats']], [True] * 10)
        self.assertEqual((room['human_count'], room['bot_count']), (10, 0))

        self.party(21, 22, 23)
        self.party(24, 25)
        self.party(26, 27)
        self.solo(28, 29, size=5)
        self.assertEqual(self.hub.claim_rank_groups(), [])
        self.solo(30, size=5)
        ident = self.check(*range(21, 31))
        for account in range(21, 31):
            self.ok(account, 'rank_accept', check_id=ident)
        group, = self.hub.claim_rank_groups()
        room = self.hub.create_match(group['reservation_id'])
        camps = {seat['account_id']: seat['camp'] for seat in room['seats']}
        for together in ((21, 22, 23), (24, 25), (26, 27)):
            self.assertEqual(len({camps[a] for a in together}), 1)

    def test_teams_are_the_most_even_split(self):
        for account, elo in enumerate((1040, 1040, 1040, 1000, 1000, 1000), 1):
            self.solo(account, size=3, elo=elo)
        self.check(*range(1, 7))
        sides, = [r['sides'] for r in self.hub._reservations.values()]
        totals = [sum(member['elo'] for member in side) for side in sides]
        self.assertEqual(abs(totals[0] - totals[1]), 40)

    def test_unfillable_queue_stays_cheap(self):
        rng = random.Random(5)
        account = 1
        for _ in range(20):  # Threes and fours can never make a five.
            count = rng.choice((3, 4))
            self.party(*range(account, account + count))
            account += count
        started = time.perf_counter()
        self.assertEqual(self.hub.claim_rank_groups(), [])
        self.assertLess(time.perf_counter() - started, .25)
        self.solo(900, 901, 902, 903, size=5)
        started = time.perf_counter()
        self.hub.claim_rank_groups()
        self.assertLess(time.perf_counter() - started, .25)
        self.assertTrue(self.hub._reservations)

    def test_only_ranked_looks_at_the_rating_and_the_gap_opens_while_waiting(self):
        self.solo(1, 2)
        self.solo(3, 4, elo=1400)
        self.hub.claim_rank_groups()
        self.assertEqual([self.queue_of(a)['status'] for a in (1, 2, 3, 4)], ['reserved'] * 4)
        self.solo(*range(11, 16), size=5, ranked=True)
        self.solo(*range(16, 21), size=5, ranked=True, elo=1400)
        self.now += 25
        self.hub.claim_rank_groups()
        self.assertEqual(self.queue_of(11)['status'], 'waiting')
        self.now += 5
        room = self.accept_all(*range(11, 21))
        self.assertEqual((room['ranked'], room['team_size'], room['human_count']), (True, 5, 10))

    def test_casual_plays_people_of_any_rating_in_waiting_order(self):
        self.solo(1)
        self.now += 1
        self.solo(2, elo=3000)
        self.now += 1
        self.solo(3)
        self.check(1, 2)
        self.assertEqual(self.queue_of(3)['status'], 'waiting')

    def test_sizes_and_ranked_never_mix(self):
        self.solo(1, size=1)
        self.solo(2, size=3)
        self.solo(*range(3, 12), size=5)
        self.solo(*range(13, 22), size=5, ranked=True)
        self.hub.claim_rank_groups()
        self.assertEqual({self.queue_of(a)['status'] for a in (*range(1, 12), *range(13, 22))}, {'waiting'})
        view = self.queue_of(13)
        self.assertEqual((view['searching'], view['searching_ranked'], view['ranked']), ({1: 1, 3: 1, 5: 9}, 9, True))

    def test_ranked_is_always_5v5(self):
        self.solo(1, size=1, ranked=True)
        self.party(2, 3, size=3, ranked=True)
        self.assertEqual([self.queue_of(a)['team_size'] for a in (1, 3)], [5, 5])

    def test_one_party_room_serves_every_mode(self):
        code = self.party(1, 2, size=3)
        self.assertEqual(self.hub.room_for(1)['team_size'], 5)
        self.ok(1, 'rank_cancel')
        self.join(3, 4, 5, 6)
        for guest in (3, 4, 5):
            self.ok(guest, 'join', code=code)
        self.assertEqual(self.command(6, 'join', code=code)['error']['code'], 'room_full')
        self.assertEqual(self.command(1, 'rank_queue', team_size=1)['error']['code'], 'rank_team_incomplete')
        self.ok(1, 'rank_queue', team_size=5)

    def test_party_too_big_for_one_side_is_spread_over_both(self):
        self.party(1, 2, 3, 4, 5, size=3)
        self.assertEqual(self.hub.claim_rank_groups(), [])
        self.assertEqual(self.queue_of(1)['status'], 'waiting')
        self.solo(6, size=3)
        room = self.accept_all(1, 2, 3, 4, 5, 6)
        one, two = self.camps(room)
        self.assertEqual((len(one), len(two), one | two), (3, 3, {1, 2, 3, 4, 5, 6}))
        # Four and a pair: the pair stays together, so the four play three against one.
        self.party(11, 12, 13, 14, size=3)
        self.party(15, 16, size=3)
        sides = self.camps(self.accept_all(*range(11, 17)))
        self.assertTrue(any({15, 16} <= side for side in sides))

    def test_two_friends_play_1v1_against_each_other(self):
        self.party(1, 2, size=1)
        ident = self.check(1, 2)
        self.ok(1, 'rank_accept', check_id=ident)
        self.assertEqual(self.queue_of(1)['check']['teams'], [[True], [False]])
        self.assertEqual(self.queue_of(2)['check']['teams'], [[False], [True]])
        self.ok(2, 'rank_accept', check_id=ident)
        group, = self.hub.claim_rank_groups()
        self.assertEqual([len(side) for side in self.camps(self.hub.create_match(group['reservation_id']))], [1, 1])

    def test_leaving_the_selection_ends_a_match_made_by_the_queue(self):
        self.solo(1, 2)
        self.accept_all(1, 2)
        self.hub.detach(1, self.sessions[1])
        self.assertIsNone(self.hub.room_for(2))

    def bots(self, size):
        return [dict(tank_id=tank, tank_level=1, side=side, name='Bot') for side, count in
                (('allies', size - 1), ('enemies', size)) for tank in BOT_TANKS[:count]]

    def config(self, size):
        from bangbang.services import bot_setup_service
        return bot_setup_service.room_map_config('pk_robo', multiplayer=True, team_size=size)

    def test_queue_refuses_invalid_maps_and_fixed_ranked_map(self):
        self.join(1)
        self.ok(1, 'rank_party')
        for mode, ranked, code in [('missing_map', False, 'invalid_map'), ('happy_farm', False, 'invalid_map'),
                                   ('test_desert', False, 'invalid_map'), ('pk_robo', True, 'rank_map')]:
            with self.subTest(mode=mode):
                reply = self.command(1, 'rank_queue', team_size=5, mode=mode, ranked=ranked)
                self.assertEqual(reply['error']['code'], code)
                self.assertFalse(self.queue_of(1)['active'])

    def test_guest_and_bots_use_captains_map(self):
        from bangbang.services import bot_setup_service
        self.join(1, 2)
        code = self.ok(1, 'rank_party')['room']['code']
        self.ok(2, 'join', code=code)
        self.ok(1, 'rank_queue', team_size=3, mode='occupy_desert')
        self.assertEqual(self.queue_of(2)['mode'], 'occupy_desert')
        self.solo(3, size=3)
        party = self.hub.waiting_party(1)
        self.assertEqual(party, dict(team_size=3, mode='occupy_desert'))
        config = bot_setup_service.room_map_config(**party, multiplayer=True)
        room = self.hub.rank_bots(1, self.sessions[1], config, self.bots(3), others=True)
        self.assertEqual((room['mode_key'], room['bot_count']), ('occupy_desert', 4))
        self.assertEqual(self.queue_of(3)['status'], 'waiting')

    def test_bots_come_after_four_minutes(self):
        self.solo(1, size=5)
        self.assertNotIn('bots_ms', self.queue_of(1))  # Bots join without being announced.
        self.now += BOT_WAIT_SECONDS - 1
        self.assertFalse(self.hub.bots_due(1, self.sessions[1]))
        self.now += 1
        self.assertEqual(self.hub.claim_rank_groups(), [])
        self.assertTrue(self.hub.bots_due(1, self.sessions[1]))
        self.assertFalse(self.hub.bots_due(1, self.sessions[1]), 'one try at a time')
        self.assertEqual(self.hub.waiting_party(1), dict(team_size=5, mode='random_pk'))
        room = self.hub.rank_bots(1, self.sessions[1], self.config(5), self.bots(5), others=True)
        self.assertEqual([wait[1:] for wait in self.hub.take_waits()], [(5, False, BOT_WAIT_SECONDS * 1000)])
        self.assertEqual((room['phase'], room['ranked'], room['human_count'], room['bot_count']),
                         ('selecting', False, 1, 9))
        self.assertEqual(self.queue_of(1)['status'], 'idle')
        self.now += BOT_RETRY_SECONDS
        self.assertFalse(self.hub.bots_due(1, self.sessions[1]))

    def test_bots_join_everyone_who_waits_for_the_same_mode(self):
        self.solo(1, size=5)
        self.now += 10
        self.party(2, 3, 4)
        self.party(5, 6, 7, 8)
        self.solo(9, size=3)
        self.solo(10, size=5, ranked=True)
        room = self.hub.rank_bots(1, self.sessions[1], self.config(5), self.bots(5), others=True)
        self.assertEqual(self.camps(room), [{1, 2, 3, 4}, {5, 6, 7, 8}])
        self.assertEqual((room['human_count'], room['bot_count']), (8, 2))
        self.assertEqual([self.queue_of(a)['status'] for a in (4, 8, 9, 10)], ['idle', 'idle', 'waiting', 'waiting'])

    def test_ranked_with_bots_is_an_ordinary_match(self):
        self.solo(1, size=5, ranked=True)
        room = self.hub.rank_bots(1, self.sessions[1], self.config(5), self.bots(5), others=True)
        self.assertFalse(room['ranked'])

    def test_bots_on_request_leave_the_others_waiting(self):
        self.solo(1, 2, size=5)
        room = self.hub.rank_bots(1, self.sessions[1], self.config(5), self.bots(5))
        self.assertEqual((room['human_count'], self.queue_of(2)['status']), (1, 'waiting'))

    def test_big_party_with_bots_fills_both_sides(self):
        self.party(1, 2, 3, 4, 5, size=3)
        room = self.hub.rank_bots(1, self.sessions[1], self.config(3), self.bots(3))
        self.assertEqual((room['human_count'], room['bot_count'], self.camps(room)), (5, 1, [{1, 2, 3}, {4, 5}]))

    def test_party_with_bots_keeps_friends_on_one_side(self):
        self.party(1, 2, size=3)
        with self.assertRaises(RoomError):
            self.hub.rank_bots(2, self.sessions[2], self.config(3), self.bots(3))
        room = self.hub.rank_bots(1, self.sessions[1], self.config(3), self.bots(3))
        self.assertEqual({s['account_id'] for s in room['seats'] if s['kind'] == 'human' and s['camp'] == 1}, {1, 2})
        self.assertEqual((room['human_count'], room['bot_count']), (2, 4))

    def test_missing_bots_leave_the_player_in_the_queue(self):
        self.solo(1, size=5)
        with self.assertRaises(RoomError):
            self.hub.rank_bots(1, self.sessions[1], self.config(5), self.bots(3))
        self.assertEqual(self.queue_of(1)['status'], 'waiting')
        self.assertIsNone(self.hub.room_for(1))

    def test_request_shapes(self):
        base = dict(v=1, request_id='a')
        for good in (dict(action='status', ready_check=True), dict(action='rank_queue', team_size=3, mode='pk_robo'),
                     dict(action='rank_queue', ranked=True), dict(action='rank_queue'), dict(action='rank_party'),
                     dict(action='rank_accept', check_id='rank-1')):
            validate_request({**base, **good})
        for bad in (dict(action='status', ready_check=1), dict(action='rank_queue', team_size=2),
                    dict(action='rank_queue', team_size=True), dict(action='rank_queue', ranked=1),
                    dict(action='rank_queue', mode='bad map'), dict(action='rank_party', team_size=5), dict(action='rank_accept'),
                    dict(action='rank_decline', check_id=''), dict(action='rank_cancel', team_size=1)):
            with self.assertRaises(ValueError):
                validate_request({**base, **bad})


if __name__ == '__main__':
    unittest.main()
