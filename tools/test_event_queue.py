"""Ghép trận trong tab Sự kiện, và tank chung của Đấu Nhân Bản được chốt khi còn hơn 10 giây."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'server'), str(ROOT / 'tools')]

from test_ready_check import ReadyCheck as Base
from bangbang.network import multiplayer_gate
from bangbang.network.multiplayer_gate import MultiplayerGate
from bangbang.services import bot_setup_service, match_waits
from bangbang.services.room_service import (ALL_LOCKED_SECONDS, BOT_WAIT_SECONDS, CLONE_SETTLE_SECONDS, RoomError,
                                            validate_request)

THOR, NARUTO, PIKACHU = 10000039, 10000019, 10000003


class Helpers(Base):
    def event(self, *accounts, mode='clone', size=1, **fields):
        self.join(*accounts)
        for account in accounts:
            self.ok(account, 'rank_queue', team_size=size, entertainment_mode=mode, **fields)

    def meet(self, *accounts):
        """Everyone accepts; returns the room they land in."""
        self.hub.claim_rank_groups()
        for account in accounts:
            self.ok(account, 'rank_accept', check_id=self.queue_of(account)['check']['id'])
        groups = self.hub.claim_rank_groups()
        self.assertEqual(len(groups), 1)
        return self.hub.create_match(groups[0]['reservation_id'])

    def vote(self, account, tank, skin=0, **options):
        return self.hub.select(account, self.sessions[account], public=dict(tank_id=tank, external_id=skin),
                               private=dict(state=dict(tank_id=tank, tank_ext=skin), other_brief=b'\0' * 40), **options)

    def room(self, account):
        self.queue_of(account)  # Every connection asks several times a second; that runs the clock.
        return self.hub.room_for(account, self.sessions[account])

    def tanks(self, room, camp):
        return [seat['tank_id'] for seat in room['seats'] if seat['camp'] == camp and seat['kind'] != 'empty']


class EventQueue(Helpers):
    def test_every_event_finds_a_match_on_one_of_its_maps(self):
        for base, (mode, maps) in enumerate({'happy': {80, 81}, 'fireball': {130}, 'firepower': None, 'clone': None}.items()):
            with self.subTest(mode=mode):
                a, b = 10 * base + 1, 10 * base + 2
                self.event(a, b, mode=mode)
                self.assertEqual(self.queue_of(a)['entertainment_mode'], mode)
                room = self.meet(a, b)
                self.assertEqual((room['entertainment_mode'], room['phase'], room['ranked']), (mode, 'selecting', False))
                pool = bot_setup_service.RANDOM_POOLS['random_pk']
                self.assertIn(room['map_id'], maps or {bot_setup_service.MAP_REGISTRY[key]['map_id'] for key in pool})

    def test_two_modes_never_meet(self):
        self.solo(1)
        self.event(2, mode='clone')
        self.event(3, mode='firepower')
        self.event(4, mode='clone', size=3)
        self.hub.claim_rank_groups()
        self.assertEqual({self.queue_of(a)['status'] for a in (1, 2, 3, 4)}, {'waiting'})
        queue = self.queue_of(1)
        self.assertEqual(queue['searching'], {1: 1, 3: 0, 5: 0})
        self.assertEqual(queue['searching_events'], {'clone': {1: 1, 3: 1}, 'firepower': {1: 1}})
        self.event(5, mode='clone')
        self.hub.claim_rank_groups()
        self.assertEqual([self.queue_of(a)['status'] for a in (1, 2, 3, 4, 5)],
                         ['waiting', 'reserved', 'waiting', 'waiting', 'reserved'])

    def test_cancel_and_decline(self):
        self.event(1, 2)
        self.ok(1, 'rank_cancel')
        self.assertFalse(self.queue_of(1)['active'])
        self.ok(1, 'rank_queue', team_size=1, entertainment_mode='clone')
        self.hub.claim_rank_groups()
        self.ok(1, 'rank_decline', check_id=self.queue_of(1)['check']['id'])
        self.assertEqual((self.queue_of(1)['status'], self.queue_of(2)['status']), ('idle', 'waiting'))
        self.assertEqual(self.queue_of(2)['entertainment_mode'], 'clone')

    def test_a_party_stays_on_one_side(self):
        self.join(1, 2, 3)
        code = self.ok(1, 'rank_party')['room']['code']
        for guest in (2, 3):
            self.ok(guest, 'join', code=code)
        self.assertEqual(self.command(2, 'rank_queue', team_size=3, entertainment_mode='happy')['error']['code'],
                         'owner_required')
        self.ok(1, 'rank_queue', team_size=3, entertainment_mode='happy')
        self.assertEqual(self.queue_of(3)['entertainment_mode'], 'happy')
        self.event(4, 5, 6, mode='happy', size=3)
        room = self.meet(1, 2, 3, 4, 5, 6)
        self.assertEqual(self.camps(room), [{1, 2, 3}, {4, 5, 6}])

    def test_refused_requests(self):
        self.join(1)
        for fields, code in [(dict(entertainment_mode='clone', ranked=True), 'rank_event'),
                             (dict(entertainment_mode='happy', mode='pk_robo'), 'invalid_map'),
                             (dict(entertainment_mode='clone', mode='happy_farm'), 'invalid_map')]:
            with self.subTest(fields=fields):
                self.assertEqual(self.command(1, 'rank_queue', team_size=5, **fields)['error']['code'], code)
        with self.assertRaises(ValueError):
            validate_request(dict(v=1, request_id='x', action='rank_queue', team_size=1, entertainment_mode='nope'))

    def test_bots_take_the_free_seats_of_an_event(self):
        self.solo(9, size=3)
        for account, mode in ((1, 'happy'), (2, 'fireball'), (3, 'firepower'), (4, 'clone')):
            with self.subTest(mode=mode):
                self.event(account, mode=mode, size=3)
                self.now += BOT_WAIT_SECONDS
                self.assertTrue(self.hub.bots_due(account, self.sessions[account]))
                party = self.hub.waiting_party(account)
                self.assertEqual(party['entertainment_mode'], mode)
                gate = MultiplayerGate(None, dict(char_id=account, tank_id=THOR), None, None, None, hub=self.hub)
                gate._refresh_profile, gate.generation = lambda: None, self.sessions[account]
                with patch.object(bot_setup_service, 'load_setup', return_value=bot_setup_service.default_setup()):
                    config, roster = gate._bot_match()
                room = self.hub.rank_bots(account, self.sessions[account], config, roster, others=True)
                self.assertEqual((room['entertainment_mode'], room['human_count'], room['bot_count']), (mode, 1, 5))
                self.assertEqual(self.hub.take_waits()[-1][1:], (3, match_waits.EVENTS[mode], BOT_WAIT_SECONDS * 1000))
        self.assertEqual(self.queue_of(9)['status'], 'waiting', 'somebody waiting for an ordinary match is left alone')

    def test_events_have_their_own_expected_wait(self):
        self.solo(1)
        self.event(2)
        self.hub.expected_waits = {(1, 0): [1000] * 24, (1, match_waits.EVENTS['clone']): [7000] * 24}
        self.assertEqual([self.queue_of(a)['expected_ms'] for a in (1, 2)], [1000, 7000])


class CloneTank(Helpers):
    def start(self, size=3, votes=(THOR, THOR, NARUTO, PIKACHU, PIKACHU, PIKACHU)):
        people = range(1, size * 2 + 1)
        self.event(*people, size=size)
        room = self.meet(*people)
        for account, tank in zip(people, votes):
            self.vote(account, tank)
        return room

    def test_settled_with_more_than_ten_seconds_left(self):
        self.start()
        self.now += 60 - CLONE_SETTLE_SECONDS - .5
        self.assertIsNone(self.room(1)['clone_tanks'])
        self.vote(3, PIKACHU)  # Still open.
        self.now += .5
        self.hub.drain(6, self.sessions[6])  # Any player's connection keeps the clock.
        room = self.room(1)
        camp = next(seat['camp'] for seat in room['seats'] if seat['account_id'] == 1)
        mine = {seat['account_id'] for seat in room['seats'] if seat['camp'] == camp}
        self.assertGreaterEqual(room['selection_remaining_ms'], 10_000)
        self.assertEqual(room['phase'], 'selecting')
        self.assertEqual(room['locked_ids'], [1, 2, 3, 4, 5, 6])
        if mine == {1, 2, 3}:
            self.assertEqual(room['clone_tanks'], {'1': THOR, '2': PIKACHU})
        for side in (1, 2):
            self.assertEqual(set(self.tanks(room, side)), {room['clone_tanks'][str(side)]})
        kinds = [event['kind'] for event in self.hub.drain(2, self.sessions[2])]
        self.assertIn('selection_all_locked', kinds, 'every page gets the whole roster again')

    def test_nobody_changes_the_tank_afterwards_but_the_skin_stays_free(self):
        self.start()
        self.now += 60 - CLONE_SETTLE_SECONDS
        camp = str(next(seat['camp'] for seat in self.room(1)['seats'] if seat['account_id'] == 1))
        tank = self.room(1)['clone_tanks'][camp]
        other = next(t for t in (THOR, NARUTO, PIKACHU) if t != tank)
        for options in ({}, {'appearance': True}):
            with self.assertRaises(RoomError):
                self.vote(1, other, **options)
        self.vote(1, tank, skin=104, appearance=True)
        self.now += CLONE_SETTLE_SECONDS
        room = self.hub.prepare_battle(self.room(1)['room_id'])
        seat = next(seat for seat in room['seats'] if seat['account_id'] == 1)
        self.assertEqual((seat['tank_id'], seat['external_id']), (tank, 104))
        self.assertEqual(room['clone_tanks'][camp], tank)

    def test_everyone_locked_early_settles_at_once(self):
        self.start(size=1, votes=(THOR, NARUTO))
        self.hub.lock(1, self.sessions[1])
        self.assertIsNone(self.room(1)['clone_tanks'])
        self.hub.lock(2, self.sessions[2])
        room = self.room(1)
        self.assertEqual(sorted(room['clone_tanks'].values()), sorted((THOR, NARUTO)))
        self.assertEqual(room['selection_remaining_ms'], CLONE_SETTLE_SECONDS * 1000)

    def test_other_modes_keep_their_own_countdown(self):
        self.event(1, 2, mode='firepower')
        self.meet(1, 2)
        for account in (1, 2):
            self.hub.lock(account, self.sessions[account])
        self.assertEqual(self.room(1)['selection_remaining_ms'], ALL_LOCKED_SECONDS * 1000)
        self.assertIsNone(self.room(1)['clone_tanks'])

    def test_coming_back_after_it_is_settled(self):
        self.start()
        self.now += 60 - CLONE_SETTLE_SECONDS
        tanks = self.room(1)['clone_tanks']
        self.hub.unregister(4, self.sessions[4])
        self.sessions[4] = self.hub.register(4, dict(name='P4', tank_id=NARUTO),
                                             dict(state=dict(tank_id=NARUTO, tank_ext=0), other_brief=b'\0' * 40))
        seat = next(seat for seat in self.room(4)['seats'] if seat['account_id'] == 4)
        self.assertEqual(seat['tank_id'], tanks[str(seat['camp'])])
        self.assertIn(4, self.room(4)['locked_ids'])

    def test_bots_follow(self):
        self.event(1, size=3)
        room = self.hub.rank_bots(1, self.sessions[1], dict(self.config(3), entertainment_mode='clone'), self.bots(3))
        self.now += 60 - CLONE_SETTLE_SECONDS
        room = self.room(1)
        for side in (1, 2):
            self.assertEqual(self.tanks(room, side), [room['clone_tanks'][str(side)]] * 3)
        self.assertEqual({bot['tank_id'] for bot in room['bots']}, set(room['clone_tanks'].values()))


class GateTank(Helpers):
    """The connection of one player picks the right tank out of their own garage."""
    GARAGE = [dict(uuid=f'u{tank}', tank_id=tank, level=6, external_id=skin, cont_type=0)
              for tank, skin in ((THOR, 1), (NARUTO, 2), (PIKACHU, 3))]

    def gate(self, account, tank):
        state = dict(char_id=account, tank_id=tank, tank_ext=0, tank_level=6)
        gate = MultiplayerGate(None, state, None, None, None, hub=self.hub)
        gate.profile, gate.generation = account, self.sessions[account]
        gate._freeze_build = lambda state=None: None
        gate._public = lambda state=None: dict(tank_id=(state or gate.state)['tank_id'],
                                               external_id=(state or gate.state)['tank_ext'])
        gate._private = lambda state=None: dict(state=dict(state or gate.state), other_brief=b'\0' * 40)
        return gate

    def test_the_settled_tank_wears_the_players_own_skin(self):
        self.event(1, 2)
        self.meet(1, 2)
        self.vote(1, NARUTO)
        self.vote(2, THOR)
        self.now += 60 - CLONE_SETTLE_SECONDS
        room = self.room(1)
        won = room['clone_tanks'][str(next(s['camp'] for s in room['seats'] if s['account_id'] == 1))]
        self.assertEqual(won, NARUTO)
        gate = self.gate(1, THOR)  # As after coming back: the page still holds the primary tank.
        with patch.object(multiplayer_gate.storage, 'garage', return_value=self.GARAGE):
            room = gate._wear_clone(room)
        seat = next(s for s in room['seats'] if s['account_id'] == 1)
        self.assertEqual((seat['tank_id'], seat['external_id']), (NARUTO, 2))
        self.assertEqual((gate.state['tank_id'], gate.state['match_tank_uuid']), (NARUTO, f'u{NARUTO}'))

    def test_a_tank_nobody_bought_is_lent(self):
        self.event(1, 2)
        self.meet(1, 2)
        self.vote(1, NARUTO)
        self.now += 60 - CLONE_SETTLE_SECONDS
        gate = self.gate(1, THOR)
        with patch.object(multiplayer_gate.storage, 'garage', return_value=self.GARAGE[:1]):
            room = gate._wear_clone(self.room(1))
        self.assertEqual(gate.state['tank_id'], NARUTO)
        self.assertEqual(next(s for s in room['seats'] if s['account_id'] == 1)['tank_id'], NARUTO)

    def test_firepower_gives_teammates_different_first_tanks(self):
        self.join(1, 2)
        code = self.ok(1, 'rank_party')['room']['code']
        self.ok(2, 'join', code=code)
        self.ok(1, 'rank_queue', team_size=3, entertainment_mode='firepower')
        self.hub.rank_bots(1, self.sessions[1], dict(self.config(3), entertainment_mode='firepower'),
                           self.bots(3))
        with patch.object(multiplayer_gate.storage, 'garage', return_value=self.GARAGE):
            for account in (1, 2):
                try:
                    self.gate(account, THOR)._first_tank(dict(tank_id=THOR, tank_ext=1, tank_level=6))
                except RoomError as exc:
                    self.fail(exc)
        tanks = [s['tank_id'] for s in self.room(1)['seats'] if s['kind'] == 'human']
        self.assertEqual(len(set(tanks)), 2)


# Only the tests written here; the helpers' own tests run in test_ready_check.py.
for case in (EventQueue, CloneTank, GateTank):
    for name in dir(Base):
        if name.startswith('test_'):
            setattr(case, name, None)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(case) for case in (EventQueue, CloneTank, GateTank))


if __name__ == '__main__':
    unittest.main()
