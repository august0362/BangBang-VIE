"""Authoritative small-server room membership and HTML5 rooms-v1 protocol.

This module owns only process-local coordination. It never opens a database,
sends a socket, ticks an arena, or accepts player combat statistics from JSON.
Authenticated GATE owner threads supply trusted peer/bot snapshots and drain
their own control queues. A separate shared-match owner runs each battle once.
"""
from __future__ import annotations

from collections import OrderedDict, defaultdict, deque
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
import re
import secrets
import struct
import sys
import threading
import time

from bangbang.persistence.roster_policy import is_retired_tank
from bangbang.services import bot_setup_service as bot_setup
from bangbang.services import match_waits
from bangbang.services import perf_metrics as perf
from bangbang.services import ranked_service as ranked

REQUEST = 60006
REPLY = 60007
VERSION = 1
MAX_REQUEST_BYTES = 4096
MAX_REPLY_BYTES = 60000
MAX_PEER_EVENTS = 128
INVITE_SECONDS = 60
RECONNECT_SECONDS = 120
MAX_RANK_GAP = 50
# Few people are online: after this many seconds the allowed gap grows every second.
RANK_GAP_HOLD_SECONDS = 10
RANK_GAP_PER_SECOND = 20
# Everyone must accept a found match. The grace covers an answer still on its way.
READY_CHECK_SECONDS = 10
READY_CHECK_GRACE = 1.5
# Once every human has locked, the countdown is cut to this many seconds
# (if more remain) so players can still pick a skin before the match.
ALL_LOCKED_SECONDS = 10
# The tank everybody of a camp plays in Đấu Nhân Bản is settled this long before the match, so
# that ten full seconds are left to look at it after it has reached every screen.
CLONE_SETTLE_SECONDS = 12
RANK_TEAM_SIZE = 5
PARTY_SIZE = 5
# Nobody waits longer than this: bots take the free seats of an ordinary match.
BOT_WAIT_SECONDS = 240
BOT_RETRY_SECONDS = 30
POLICIES = ('legacy', 'elite_v1')
_IDENTIFIER = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_CODE = re.compile(r'^[0-9]{6}$')
_FIELDS = {
    'status': {'ready_check'}, 'subscribe': set(), 'online': set(),
    'create': {'mode', 'team_size', 'entertainment_mode', 'name'},
    'join': {'code', 'camp'}, 'leave': set(), 'ready': {'ready'},
    'team': {'camp', 'account_id', 'revision', 'slot'},
    'match_chat': {'match_id', 'channel', 'text'},
    'asset_progress': {'config', 'percent'},
    'kick': {'slot', 'expected_account_id', 'revision'},
    'remove_bot': {'slot', 'expected_account_id', 'revision'},
    'add_bot': {'camp', 'level', 'revision'},
    'bot_policy': {'camp', 'bot_ai', 'revision'},
    'set_map': {'mode', 'revision', 'team_size', 'entertainment_mode'},
    'invite': {'account_id', 'camp', 'revision'},
    'accept': {'invite_id'}, 'decline': {'invite_id'},
    'rank_queue': {'team_size', 'ranked', 'mode', 'entertainment_mode'}, 'rank_cancel': set(), 'rank_party': set(), 'rank_bots': set(),
    'rank_accept': {'check_id'}, 'rank_decline': {'check_id'},
    'asset_hello': {'protocol'},
    'battle_ready': {'manifest', 'config', 'ready'},
}
ASSET_PROTOCOL = 1
ASSET_READY_ACTIONS = frozenset(('asset_hello', 'battle_ready', 'asset_progress'))
_ASSET_DEBUG = os.environ.get('BB_ASSET_DEBUG') == '1'


def _asset_debug(message: str) -> None:
    if _ASSET_DEBUG:
        print('[assets] ' + message, file=sys.stderr, flush=True)


class RoomError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _need(ok, code, message):
    if not ok:
        raise RoomError(code, message)


def _integer(value, low=0, high=0xffffffff):
    return type(value) is int and low <= value <= high


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate rooms-v1 JSON key')
        result[key] = value
    return result


def validate_request(value):
    """Validate the exact public request shape, not membership or authority."""
    if not isinstance(value, dict):
        raise ValueError('Rooms-v1 request must be an object')
    action = value.get('action')
    if (type(value.get('v')) is not int or value['v'] != VERSION
            or not isinstance(action, str) or action not in _FIELDS
            or not isinstance(value.get('request_id'), str)
            or not _IDENTIFIER.fullmatch(value['request_id'])
            or set(value) - ({'v', 'request_id', 'action'} | _FIELDS[action])):
        raise ValueError('Invalid rooms-v1 envelope or fields')
    if 'camp' in value and not _integer(value['camp'], 1, 2):
        raise ValueError('Camp must be 1 or 2')
    if 'account_id' in value and not _integer(value['account_id'], 1):
        raise ValueError('Invalid account ID')
    if 'revision' in value and not _integer(value['revision'], 1):
        raise ValueError('Invalid room revision')
    if 'team_size' in value and (type(value['team_size']) is not int or value['team_size'] not in bot_setup.TEAM_SIZES):
        raise ValueError('Team size must be 1, 3, or 5')
    if action == 'join' and (not isinstance(value.get('code'), str) or not _CODE.fullmatch(value['code'])):
        raise ValueError('Room code must contain six digits')
    if action == 'ready' and type(value.get('ready')) is not bool:
        raise ValueError('Readiness must be boolean')
    if 'ranked' in value and type(value['ranked']) is not bool:
        raise ValueError('Ranked must be boolean')
    if 'ready_check' in value and type(value['ready_check']) is not bool:
        raise ValueError('Ready check support must be boolean')
    if action in ('rank_accept', 'rank_decline') and (not isinstance(value.get('check_id'), str)
                                                     or not _IDENTIFIER.fullmatch(value['check_id'])):
        raise ValueError('Ready check ID is required')
    if action in ('team', 'add_bot', 'bot_policy') and 'camp' not in value:
        raise ValueError('Camp is required')
    if action in ('team', 'kick', 'remove_bot', 'add_bot', 'bot_policy', 'set_map') and 'revision' not in value:
        raise ValueError('Room revision is required')
    if action == 'set_map' and (not isinstance(value.get('mode'), str) or not _IDENTIFIER.fullmatch(value['mode'])):
        raise ValueError('Map mode is required')
    if 'mode' in value and value['mode'] is not None and (not isinstance(value['mode'], str) or not _IDENTIFIER.fullmatch(value['mode'])):
        raise ValueError('Invalid map mode')
    if 'entertainment_mode' in value and value['entertainment_mode'] is not None:
        from bangbang.gameplay.modes.entertainment.catalog import is_entertainment_mode
        if not is_entertainment_mode(value['entertainment_mode']):
            raise ValueError('Invalid entertainment mode')
    if 'name' in value and value['name'] is not None and not isinstance(value['name'], str):
        raise ValueError('Invalid room name')
    if action in ('kick', 'remove_bot') and (not _integer(value.get('slot'), 0, 9)
                                           or not _integer(value.get('expected_account_id'), 1)):
        raise ValueError('Slot and expected occupant are required')
    if action == 'add_bot' and not _integer(value.get('level'), 1, 6):
        raise ValueError('Bot tank level must be 1..6')
    if action == 'bot_policy' and value.get('bot_ai') not in POLICIES:
        raise ValueError('Bot AI must be legacy or elite_v1')
    if action == 'invite' and 'account_id' not in value:
        raise ValueError('Invitation recipient is required')
    if action in ('accept', 'decline') and (not isinstance(value.get('invite_id'), str)
                                           or not _IDENTIFIER.fullmatch(value['invite_id'])):
        raise ValueError('Invitation ID is required')
    if action == 'team' and 'slot' in value and not _integer(value['slot'], 0, 9):
        raise ValueError('Vị trí không hợp lệ.')
    if action == 'asset_progress' and (not _integer(value.get('percent'), 0, 100)
                                       or not isinstance(value.get('config'), str)):
        raise ValueError('Tiến độ không hợp lệ.')
    if action == 'match_chat':
        body = value.get('text')
        if (value.get('channel') not in ('team', 'all') or not isinstance(value.get('match_id'), str)
                or not isinstance(body, str) or not body.strip() or len(body) > 120
                or not body.isprintable()):
            raise ValueError('Tin nhắn không hợp lệ.')
    if action == 'asset_hello' and not _integer(value.get('protocol'), 1, 0xffff):
        raise ValueError('Asset protocol version is required')
    if action == 'battle_ready':
        if type(value.get('ready')) is not bool:
            raise ValueError('Readiness must be boolean')
        for field in ('manifest', 'config'):
            token = value.get(field)
            if not isinstance(token, str) or not re.fullmatch(r'[0-9a-fA-F]{8,64}', token):
                raise ValueError('Invalid asset readiness token')
    return deepcopy(value)


def decode_request(payload):
    if not isinstance(payload, (bytes, bytearray)) or len(payload) < 2:
        raise ValueError('Truncated rooms-v1 request')
    size, = struct.unpack_from('<H', payload)
    if not 0 < size <= MAX_REQUEST_BYTES or len(payload) != size + 2:
        raise ValueError('Rooms-v1 request length mismatch')
    def invalid_constant(_):
        raise ValueError('Non-finite rooms-v1 JSON number')
    value = json.loads(bytes(payload[2:]).decode('utf-8'), object_pairs_hook=_unique_pairs,
                       parse_constant=invalid_constant)
    return validate_request(value)


def encode_reply(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if len(raw) > MAX_REPLY_BYTES:
        raise ValueError('Rooms-v1 reply is too large')
    return struct.pack('<H', len(raw)) + raw


def reply_packet(value):
    return REPLY, encode_reply(value)


def _public(profile, value):
    value = value or {}
    return dict(account_id=profile, name=str(value.get('name', 'Người chơi'))[:80],
                level=int(value.get('level', 1)), avatar_id=int(value.get('avatar_id', value.get('avatar', 0))),
                tank_id=int(value.get('tank_id', 0)), tank_level=int(value.get('tank_level', 1)),
                external_id=int(value.get('external_id', value.get('tank_ext', 0))),
                decorate_id=int(value.get('decorate_id', 0)), military_star=int(value.get('military_star', 0)),
                honor_id=int(value.get('honor_id', 0)), honor_name=str(value.get('honor_name', ''))[:80])


def _merge_public(profile, old, update):
    update = dict(update)
    if 'avatar' in update and 'avatar_id' not in update:
        update['avatar_id'] = update['avatar']
    if 'tank_ext' in update and 'external_id' not in update:
        update['external_id'] = update['tank_ext']
    return _public(profile, {**old, **update})


ANY_MAP = 'random_pk'


def _party_maps(party):
    """Every map this party agreed to play: the one it picked, or all of a random choice."""
    size, mode = party['team_size'], party['mode']
    pool = bot_setup.EVENT_MAPS.get(party['event']) if mode == ANY_MAP else None
    return frozenset(key for key in pool or bot_setup.RANDOM_POOLS.get(mode, (mode,))
                     if size in bot_setup.MAP_REGISTRY[key]['team_sizes'])


def _queue_kind(party):
    """People only ever meet others who wait for the same of these."""
    return party['team_size'], party['ranked'], party['event']


def _shared_map(parties):
    """The random choice they all made, or one map that every party agreed to."""
    if len({party['mode'] for party in parties}) == 1 and parties[0]['event'] not in bot_setup.EVENT_MAPS:
        return parties[0]['mode']
    return secrets.choice(sorted(frozenset.intersection(*map(_party_maps, parties))))


def _rank_gap(waited):
    return MAX_RANK_GAP + max(0, waited - RANK_GAP_HOLD_SECONDS) * RANK_GAP_PER_SECOND


def _party_rating(party, season):
    """Average rating; a rating from an older season counts as a fresh start."""
    ratings = [member['elo'] if member['season_id'] == season else ranked.INITIAL_RATING
               for member in party['members']]
    return sum(ratings) / len(ratings)


def _rank_sides(anchor, pool, size, season):
    """Split the longest-waiting parties of pool into two full teams, anchor in the first.

    Takes the shortest run of pool that works, then the most even split of it. A party stays
    on one side; only an anchor with more people than one team holds is spread over both.
    Returns the parties used and the members of each side.
    """
    members = anchor['members']
    seats = [len(party['members']) for party in pool]
    weight = [_party_rating(party, season) * count for party, count in zip(pool, seats)]
    memo = {}

    def fits(index, left, right):
        """Can pool[:index] fill exactly these free seats?"""
        if not left and not right:
            return True
        if not index:
            return False
        key = index, left, right
        if key not in memo:
            count = seats[index - 1]
            memo[key] = (fits(index - 1, left, right)
                         or count <= left and fits(index - 1, left - count, right)
                         or count <= right and fits(index - 1, left, right - count))
        return memo[key]

    count = len(members)
    options = [count] if count <= size else sorted(range(count - size, size + 1), key=lambda own: abs(2 * own - count))
    found = ((used, own) for used in range(len(pool) + 1) for own in options
             if fits(used, size - own, size - (count - own)))
    used, own = next(found, (None, None))
    if used is None:
        return None
    best = None

    def search(index, left, right, difference, chosen):
        nonlocal best
        if not fits(index, left, right):
            return
        if not left and not right:
            if best is None or abs(difference) < best[0]:
                best = abs(difference), chosen
            return
        taken, points = seats[index - 1], weight[index - 1]
        if taken <= left:
            search(index - 1, left - taken, right, difference + points, chosen + ((index - 1, 0),))
        if taken <= right:
            search(index - 1, left, right - taken, difference - points, chosen + ((index - 1, 1),))
        search(index - 1, left, right, difference, chosen)

    search(used, size - own, size - (count - own), _party_rating(anchor, season) * (2 * own - count), ())
    parties, sides = [anchor], [members[:own], members[own:]]
    for index, side in sorted(best[1]):
        parties.append(pool[index])
        sides[side] += pool[index]['members']
    return parties, sides


def _rank_teams(pending, season, now):
    """Full matches of one size, the longest wait first. Only ranked looks at the rating.

    People meet only when one map suits all of them.
    """
    size, by_rating = pending[0]['team_size'], pending[0]['ranked']
    waiting = sorted(pending, key=lambda party: (party['queued'], party['profile_id']))
    while sum(len(party['members']) for party in waiting) >= size * 2:
        for anchor in waiting:
            rating = _party_rating(anchor, season)
            pool = [party for party in waiting if party is not anchor and (
                not by_rating or abs(_party_rating(party, season) - rating)
                <= _rank_gap(now - min(party['queued'], anchor['queued'])))]
            shared = {}  # Many maps give the same company; try each company once, the largest first.
            for key in _party_maps(anchor):
                company = [party for party in pool if key in _party_maps(party)]
                shared[tuple(party['profile_id'] for party in company)] = company
            match = next(filter(None, (_rank_sides(anchor, company, size, season)
                                       for _, company in sorted(shared.items(), key=lambda item: -len(item[0])))), None)
            if match:
                break
        else:
            return
        yield match
        used = {party['profile_id'] for party in match[0]}
        waiting = [party for party in waiting if party['profile_id'] not in used]


def _rank_members(reservation):
    return [member['profile_id'] for side in reservation['sides'] for member in side]


class RoomHub:
    """One process-local authority for seats, invitations, and queue reservation."""
    def __init__(self, *, clock=None, wall_clock=None, code_factory=None,
                 reconnect_grace=RECONNECT_SECONDS):
        self._guard = threading.RLock()
        self._clock = clock or time.monotonic
        self._wall = wall_clock or time.time
        self._code_factory = code_factory or (lambda: secrets.randbelow(900000) + 100000)
        self.reconnect_grace = float(reconnect_grace)
        self._peers = {}
        self._rooms = {}
        self._membership = {}
        self._invites = {}
        self._queue = OrderedDict()
        self._reservations = {}
        self._reserved = {}
        self._sequence = 0
        self._bot_id = 1900000000
        self.finished_waits = deque(maxlen=5000)  # for match_waits, which also fills expected_waits
        self.expected_waits = {}
        self._asset_stats = dict(prepared=0, ready=0, timed_out=0)

    def _peer(self, profile, generation=None, *, connected=True):
        peer = self._peers.get(profile)
        _need(peer is not None and (not connected or peer['connected'])
              and (generation is None or peer['generation'] == generation),
              'session_changed', 'Phiên game đã thay đổi. Hãy tải lại trang.')
        return peer

    def _status(self, peer):
        profile = peer['profile_id']
        if profile in self._reserved:
            return 'rank_reserved'
        if self._rank_key(profile) in self._queue:
            return 'rank_queue'
        room = self._rooms.get(self._membership.get(profile))
        return room['phase'] if room else peer['status']

    def _available(self, peer):
        profile = peer['profile_id']
        return (peer['connected'] and profile not in self._membership
                and profile not in self._queue and profile not in self._reserved
                and peer['status'] == 'lobby')

    def _emit(self, profile, kind, **data):
        peer = self._peers.get(profile)
        if peer is None or not peer['connected']:
            return
        event = dict(kind=kind, **deepcopy(data))
        queue = peer['events']
        # Notifications are control-plane state, not battle packets. Replacing
        # stale snapshots keeps a slow browser from building an unbounded queue.
        if kind in ('presence_changed', 'room_changed', 'invitation_changed', 'queue_changed'):
            queue = deque(e for e in queue if not (e['kind'] == kind and
                           (kind != 'room_changed' or e.get('room_id') == data.get('room_id'))))
            peer['events'] = queue
        if len(queue) >= MAX_PEER_EVENTS:
            queue.popleft()
            peer['needs_resync'] = True
        queue.append(event)

    def _presence(self):
        for profile, peer in self._peers.items():
            if peer['connected']:
                self._emit(profile, 'presence_changed')

    def _human_seats(self, room):
        return [seat for seat in room['seats'] if seat and seat['kind'] == 'human']

    def _broadcast(self, room, kind, **data):
        for seat in self._human_seats(room):
            if self._membership.get(seat['account_id']) == room['room_id']:
                self._emit(seat['account_id'], kind, room_id=room['room_id'], **data)

    def _changed(self, room, reason, actor_id=0, *, reset_ready=False):
        if reset_ready and room['phase'] == 'waiting':
            for seat in self._human_seats(room):
                seat['ready'] = seat['account_id'] == room['owner_id']
        if reset_ready:
            self._reset_assets(room)
        room['revision'] += 1
        self._broadcast(room, 'room_changed', revision=room['revision'], reason=reason, actor_id=actor_id)
        self._presence()

    def _room_for(self, profile):
        room = self._rooms.get(self._membership.get(profile))
        _need(room is not None, 'not_in_room', 'Bạn chưa ở trong phòng.')
        return room

    def _waiting(self, room, *, casual=False):
        _need(room['phase'] == 'waiting', 'room_started', 'Phòng đang chọn xe hoặc đang trong trận.')
        if casual:
            _need(not room['ranked'], 'ranked_locked', 'Đội hình đấu rank do server ghép.')

    def _owner(self, profile, room):
        _need(profile == room['owner_id'], 'owner_required', 'Chỉ chủ phòng được thực hiện thao tác này.')

    def _revision(self, room, revision):
        _need(type(revision) is int and revision == room['revision'], 'room_changed',
              'Phòng vừa thay đổi. Hãy kiểm tra lại đội hình.')

    def _team_size(self, room):
        size = room['config'].get('team_size', 5)
        return size if type(size) is int and size in bot_setup.TEAM_SIZES else 5

    def _camp_slots(self, room, camp):
        limit = self._team_size(room)
        base = 0 if camp == 1 else 5
        return list(range(base, base + limit))

    def _empty_slot(self, room, camp):
        choices = self._camp_slots(room, camp)
        for slot in choices:
            if room['seats'][slot] is None:
                return slot
        return None

    def _join_slot(self, room, camp=None):
        if room['rank_party']:
            _need(camp in (None, 1), 'rank_party_camp', 'Phòng đội chỉ có một phe.')
            camps = [1]
        elif camp is None:
            def weight(side):
                seats = [room['seats'][s] for s in self._camp_slots(room, side)]
                return (sum(bool(s and s['kind'] == 'human') for s in seats),
                        sum(s is not None for s in seats), side)
            camps = sorted((1, 2), key=weight)
        else:
            _need(_integer(camp, 1, 2), 'invalid_camp', 'Phe không hợp lệ.')
            camps = [camp]
        for side in camps:
            slot = self._empty_slot(room, side)
            if slot is not None:
                return slot
        limit = self._team_size(room)
        raise RoomError('room_full', f'Phe này đã đủ {limit} người hoặc phòng đã đầy.')

    def _human(self, peer, slot, ready=False):
        return dict(kind='human', slot=slot, camp=1 if slot < 5 else 2,
                    account_id=peer['profile_id'], public=deepcopy(peer['public']),
                    private=deepcopy(peer['private']), ready=bool(ready), connected=peer['connected'],
                    joined=self._clock(), disconnected_at=None, grace_reported=False)

    def _bot(self, room, record, slot):
        _need(isinstance(record, dict) and _integer(record.get('tank_id'), 1)
              and not is_retired_tank(record.get('tank_id'))
              and _integer(record.get('tank_level'), 1, 6), 'invalid_bot', 'Bot chưa có cấu hình hợp lệ.')
        record = deepcopy(record)
        used = {s['account_id'] for s in room['seats'] if s}
        account = record.get('acct_id')
        if not _integer(account, 1) or account in used or account in self._peers:
            while self._bot_id in used or self._bot_id in self._peers:
                self._bot_id += 1
            account = self._bot_id
            self._bot_id += 1
        record.update(acct_id=account, camp=1 if slot < 5 else 2, in_room=True, ready=1,
                      level=1, tank_level=1, room_bot=True, honor_id=0, honor_name='')
        record.setdefault('char_uuid', 'room-bot-' + str(account))
        public = _public(account, record)
        return dict(kind='bot', slot=slot, camp=record['camp'], account_id=account,
                    public=public, private=record, ready=True, connected=True)

    def _new_room(self, config, ranked=False):
        _need(isinstance(config, dict) and _integer(config.get('map_id'), 1)
              and _integer(config.get('mode'), 1, 255), 'invalid_room', 'Cấu hình phòng chưa hợp lệ.')
        _need(config['map_id'] in bot_setup.BOT_MAPS and not config.get('tank_test'),
              'invalid_map', 'Bản đồ này không khả dụng trong phòng nhiều người chơi.')
        team_size = config.get('team_size', 5)
        _need(type(team_size) is int and team_size in bot_setup.TEAM_SIZES,
              'invalid_team_size', 'Quy mô đội hình phải là 1v1, 3v3 hoặc 5v5.')
        mode_key = config.get('mode_key') or bot_setup.mode_for_map_id(config['map_id'])
        _need(mode_key is not None, 'invalid_map', 'Bản đồ này chưa được hỗ trợ.')
        code = None
        for _ in range(100):
            candidate = self._code_factory()
            if isinstance(candidate, str) and _CODE.fullmatch(candidate):
                candidate = int(candidate)
            if _integer(candidate, 100000, 999999) and candidate not in self._rooms:
                code = candidate
                break
        _need(code is not None, 'room_codes_busy', 'Chưa tạo được mã phòng. Hãy thử lại.')
        policies = config.get('bot_ai_camps', {'1': config.get('bot_ai', 'legacy'), '2': config.get('bot_ai', 'legacy')})
        _need(isinstance(policies, dict) and set(map(str, policies)) == {'1', '2'},
              'invalid_policy', 'Cần chọn AI bot cho cả hai phe.')
        policies = {str(k): v for k, v in policies.items()}
        _need(all(value in POLICIES for value in policies.values()), 'invalid_policy', 'AI bot không hợp lệ.')
        try:
            bot_setup.validate_map_compatibility(
                mode_key,
                bot_ai_allies=policies['1'],
                bot_ai_enemies=policies['2'],
                team_size=team_size,
                multiplayer=True,
                map_id=config['map_id'],
            )
        except ValueError as exc:
            raise RoomError('invalid_map', str(exc))
        copied = deepcopy(config)
        copied.update(room_id=code, code=str(code), name=str(config.get('name', 'Phòng chơi cùng'))[:80],
                      room_type=9 if ranked else int(config.get('room_type', 2)), ranked=bool(ranked),
                      mode_key=mode_key, team_size=team_size,
                      bot_ai_camps=policies, max_num=team_size * 2, min_num=2, ob_num=0)
        return dict(room_id=code, code=str(code), owner_id=0, revision=1, phase='waiting',
                    ranked=bool(ranked), rank_party=False, matched=False, config=copied, seats=[None] * 10, locked=set(),
                    selection_deadline=None, selection_id=None, start_claim=None, runtime_ids=None,
                    asset_state=self._new_asset_state())

    def _new_asset_state(self):
        return dict(prepared=False, phase='idle', manifest='', config='', requirements=None,
                    required=set(), ready={}, deadline=None, timed_out=False, protocol=ASSET_PROTOCOL,
                    prep='', timeout_ms=0)

    def _reset_assets(self, room):
        """Drop readiness/resolution when the battle configuration changes."""
        state = room.get('asset_state')
        if state and (state.get('prepared') or state.get('required') or state.get('ready')):
            room['asset_state'] = self._new_asset_state()
            room['start_claim'] = None

    def _asset_state(self, room):
        state = room.get('asset_state')
        if state is None:
            state = room['asset_state'] = self._new_asset_state()
        return state

    def _peer_asset_protocol(self, profile):
        peer = self._peers.get(profile)
        return int((peer or {}).get('asset_protocol') or 0)

    def _battle_participants(self, room):
        participants = []
        for seat in room['seats']:
            if not seat:
                continue
            public = seat.get('public') or {}
            private = seat.get('private') or {}
            if seat['kind'] == 'human':
                tank_id = public.get('tank_id') or private.get('tank_id')
                external = public.get('external_id')
                if external is None:
                    external = private.get('tank_ext')
            else:
                tank_id = private.get('tank_id')
                external = private.get('tank_ext', private.get('external_id'))
            gear = None
            for key in ('gear', 'equipment', 'equips', 'gear_ids'):
                value = private.get(key)
                if isinstance(value, (list, tuple)):
                    gear = list(value)
                    break
            participants.append(dict(tank_id=tank_id, external_id=external, gear=gear,
                                     camp=seat.get('camp'), object_id=seat.get('account_id')))
        return participants

    def _prepare_assets(self, room):
        state = self._asset_state(room)
        if state['prepared']:
            return state
        required = {seat['account_id'] for seat in self._human_seats(room)
                    if seat['connected'] and self._peer_asset_protocol(seat['account_id']) >= 1}
        _asset_debug(f"prepare room={room['room_id']} required={sorted(required)}")
        state.update(required=required, ready={}, timed_out=False, prep=secrets.token_hex(8))
        if not required:
            state.update(prepared=True, phase='skipped')
            return state
        try:
            from bangbang.services import asset_manifest
            config = dict(room['config'])
            resolver = asset_manifest.RESOLVER
            requirements = dict(resolver.requirements(config, self._battle_participants(room)))
            # Bind the acknowledgement to this preparation generation so an ack
            # from an earlier reset cannot satisfy a later identical match.
            requirements['config'] = hashlib.sha256(
                (str(requirements.get('config') or '') + state['prep']).encode('utf-8')
            ).hexdigest()[:24]
            requirements['prep'] = state['prep']
            timeout = asset_manifest.readiness_timeout()
            state['requirements'] = requirements
            state['manifest'] = requirements['manifest']
            state['config'] = requirements['config']
            state['protocol'] = requirements['protocol']
            state['timeout_ms'] = int(timeout * 1000)
        except Exception as exc:  # never let asset metadata block the room
            state.update(prepared=True, phase='unavailable', requirements=None, manifest='', config='')
            self._broadcast(room, 'assets_unavailable', reason=str(exc)[:120])
            return state
        state.update(prepared=True, phase='preparing',
                     deadline=self._clock() + timeout)
        self._asset_stats['prepared'] += 1
        room['start_claim'] = None
        self._broadcast(room, 'assets_required', manifest=state['manifest'],
                        config=state['config'], protocol=state['protocol'],
                        prep=state['prep'], deadline_ms=int(timeout * 1000))
        return state

    def _assets_ready(self, room):
        state = self._asset_state(room)
        if not state['prepared']:
            self._prepare_assets(room)
        if state['phase'] in ('skipped', 'unavailable', 'timed_out'):
            return True
        required = {profile for profile in state['required']
                    if self._peers.get(profile, {}).get('connected')}
        if not required:
            state['phase'] = 'skipped'
            return True
        if all(profile in state['ready'] for profile in required):
            if state['phase'] != 'ready':
                self._asset_stats['ready'] += 1
            state['phase'] = 'ready'
            return True
        if state['deadline'] is not None and self._clock() >= state['deadline']:
            state['timed_out'] = True
            state['phase'] = 'timed_out'
            self._asset_stats['timed_out'] += 1
            _asset_debug(f"timeout room={room['room_id']} missing={sorted(required - set(state['ready']))}")
            for profile in sorted(required - set(state['ready'])):
                self._emit(profile, 'asset_timeout', room_id=room['room_id'])
            self._broadcast(room, 'assets_timed_out', manifest=state['manifest'],
                            config=state['config'],
                            missing=sorted(required - set(state['ready'])))
            return True
        if state['phase'] == 'preparing':
            state['phase'] = 'ready_check'
        return False

    def asset_metrics(self):
        with self._guard:
            active = sum(1 for room in self._rooms.values()
                         if (room.get('asset_state') or {}).get('prepared')
                         and (room.get('asset_state') or {}).get('phase') in ('preparing', 'ready_check'))
            return dict(self._asset_stats, active=active)

    def active_room_count(self):
        with self._guard:
            return len(self._rooms)

    def asset_hello(self, profile_id, generation, protocol):
        with self._guard:
            peer = self._peer(profile_id, generation)
            changed = int(peer.get('asset_protocol') or 0) != int(protocol)
            _asset_debug(f"hello profile={profile_id} protocol={protocol} changed={changed}")
            peer['asset_protocol'] = int(protocol)
            room = self._rooms.get(self._membership.get(profile_id))
            if changed and room and self._asset_state(room)['prepared']:
                self._reset_assets(room)
            return peer['asset_protocol']

    def battle_ready(self, profile_id, generation, manifest, config, ready):
        with self._guard:
            peer = self._peer(profile_id, generation)
            room = self._rooms.get(self._membership.get(profile_id))
            _need(room is not None, 'not_in_room', 'Bạn chưa ở trong phòng.')
            state = self._asset_state(room)
            _need(state['prepared'] and state['requirements'] is not None,
                  'assets_not_prepared', 'Phòng chưa yêu cầu tài nguyên trận đấu.')
            _need(manifest == state['manifest'] and config == state['config'],
                  'stale_asset_readiness', 'Yêu cầu tĂ i nguyên đã thay đổi. Hãy tải lại.')
            _asset_debug(f"ack profile={profile_id} ready={ready} stale="
                         f"{not (manifest == state['manifest'] and config == state['config'])}")
            if not ready:
                state['ready'].pop(profile_id, None)
            elif profile_id in state['required']:
                state['ready'][profile_id] = self._clock()
            required = {p for p in state['required'] if self._peers.get(p, {}).get('connected')}
            remaining = sorted(required - set(state['ready']))
            self._emit(profile_id, 'asset_ready', room_id=room['room_id'],
                       manifest=manifest, remaining=remaining)
            return remaining

    def _fill_bots(self, room, bots):
        limit = self._team_size(room)
        for record in bots:
            camp = record.get('camp')
            if camp is None:
                camp = 1 if record.get('side') == 'allies' else 2
            _need(_integer(camp, 1, 2), 'invalid_camp', 'Phe bot không hợp lệ.')
            slot = self._empty_slot(room, camp)
            _need(slot is not None, 'room_full', f'Mỗi phe chỉ có tối đa {limit} vị trí.')
            room['seats'][slot] = self._bot(room, record, slot)

    def register(self, profile_id, public, private=None, status='lobby'):
        _need(_integer(profile_id, 1), 'invalid_profile', 'Nhân vật không hợp lệ.')
        with self._guard:
            old = self._peers.get(profile_id)
            _need(old is None or not old['connected'], 'already_online', 'Nhân vật đang mở trong phiên khác.')
            generation = secrets.token_hex(12)
            self._sequence += 1
            peer = dict(profile_id=profile_id, generation=generation, public=_public(profile_id, public),
                        private=deepcopy(private or {}), status=str(status), connected=True,
                        events=deque(), requests=OrderedDict(), sequence=self._sequence,
                        needs_resync=False, asset_protocol=0, ready_check=False, rank_notice=None)
            self._peers[profile_id] = peer
            room = self._rooms.get(self._membership.get(profile_id))
            if room:
                seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
                seat.update(connected=True, disconnected_at=None, grace_reported=False)
                if room['phase'] in ('waiting', 'selecting'):
                    seat.update(public=deepcopy(peer['public']), private=deepcopy(peer['private']))
                    if room['config'].get('clone_tanks'):
                        from bangbang.gameplay.modes.entertainment.clone_mode import wear_clone
                        wear_clone(seat, int(room['config']['clone_tanks'][str(seat['camp'])]))
                self._broadcast(room, 'peer_reconnected', account_id=profile_id)
                # A reconnect during selection may carry a new loadout; drop the
                # prepared generation so requirements are recomputed, never stale.
                self._changed(room, 'reconnected', profile_id,
                              reset_ready=room['phase'] == 'selecting')
            self._presence()
            return generation

    def update_peer(self, profile_id, generation, *, public=None, private=None, status=None):
        with self._guard:
            peer = self._peer(profile_id, generation)
            old = (peer['public'], peer['status'])
            if public is not None:
                peer['public'] = _merge_public(profile_id, peer['public'], public)
            if private is not None:
                peer['private'] = deepcopy(private)
            if status is not None:
                peer['status'] = str(status)
            room = self._rooms.get(self._membership.get(profile_id))
            if room and room['phase'] == 'waiting':
                seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
                changed = seat['public'] != peer['public']
                seat.update(public=deepcopy(peer['public']), private=deepcopy(peer['private']))
                if changed:
                    self._changed(room, 'member_changed', profile_id)
            if old != (peer['public'], peer['status']):
                self._presence()

    def update_waiting_player(self, profile_id, generation, *, public, private):
        """Commit an owned garage/loadout change against the waiting barrier.

        Unlike presence refresh, this operation must fail if selection won the
        race. The GATE stages its local state and only commits it after success.
        """
        with self._guard:
            peer = self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            self._waiting(room, casual=True)
            _need(isinstance(public, dict) and isinstance(private, dict),
                  'invalid_profile', 'Cấu hình người chơi chưa hợp lệ.')
            updated_public = _merge_public(profile_id, peer['public'], public)
            updated_private = deepcopy(private)
            seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
            changed = seat['public'] != updated_public or seat['private'] != updated_private
            peer.update(public=updated_public, private=updated_private)
            seat.update(public=deepcopy(updated_public), private=deepcopy(updated_private))
            if changed:
                self._changed(room, 'member_changed', profile_id, reset_ready=True)
            return self._public_room(room)

    def unregister(self, profile_id, generation):
        with self._guard:
            peer = self._peers.get(profile_id)
            if peer is None or peer['generation'] != generation or not peer['connected']:
                return False
            peer['connected'] = False
            self._cancel_rank(profile_id, 'left')
            room = self._rooms.get(self._membership.get(profile_id))
            if room and room['phase'] == 'waiting':
                self._leave_waiting(profile_id, room, 'disconnected')
            elif room:
                seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
                seat.update(connected=False, disconnected_at=self._clock(), grace_reported=False)
                if room.get('start_claim') and room['start_claim']['coordinator_id'] == profile_id:
                    room['start_claim'] = None
                self._broadcast(room, 'peer_disconnected', account_id=profile_id,
                                grace_seconds=self.reconnect_grace)
                self._changed(room, 'disconnected', profile_id)
            for key, invitation in list(self._invites.items()):
                if profile_id in (invitation['from_id'], invitation['to_id']):
                    del self._invites[key]
                    self._emit(invitation['to_id'], 'invitation_changed', invite_id=key)
            self._presence()
            return True

    def create(self, profile_id, generation, config, bots=(), *, rank_party=False):
        with self._guard:
            peer = self._peer(profile_id, generation)
            _need(self._available(peer), 'player_busy', 'Hãy rời phòng hoặc hàng chờ hiện tại trước.')
            room = self._new_room(config)
            room['rank_party'] = rank_party
            camp = config.get('camp', 1)
            _need(_integer(camp, 1, 2), 'invalid_camp', 'Phe chủ phòng không hợp lệ.')
            slot = 0 if camp == 1 else 5
            room['owner_id'] = profile_id
            room['seats'][slot] = self._human(peer, slot, True)
            self._fill_bots(room, bots)
            self._rooms[room['room_id']] = room
            self._membership[profile_id] = room['room_id']
            self._changed(room, 'created', profile_id)
            return self._public_room(room)

    def join(self, profile_id, generation, code, camp=None):
        with self._guard:
            peer = self._peer(profile_id, generation)
            _need(self._available(peer), 'player_busy', 'Bạn đang ở trong phòng, trận hoặc hàng chờ.')
            _need(isinstance(code, str) and _CODE.fullmatch(code), 'invalid_code', 'Mã phòng phải gồm 6 chữ số.')
            room = self._rooms.get(int(code))
            _need(room is not None and not room['ranked'], 'room_missing', 'Không tìm thấy phòng chơi thường này.')
            self._waiting(room, casual=True)
            self._party_idle(room)
            slot = self._join_slot(room, camp)
            room['seats'][slot] = self._human(peer, slot)
            self._membership[profile_id] = room['room_id']
            self._changed(room, 'joined', profile_id, reset_ready=True)
            return self._public_room(room)

    def _delete_room(self, room):
        if room['rank_party']:
            self._cancel_rank(room['owner_id'])
        self._rooms.pop(room['room_id'], None)
        for seat in self._human_seats(room):
            if self._membership.get(seat['account_id']) == room['room_id']:
                self._membership.pop(seat['account_id'], None)
        for key, invite in list(self._invites.items()):
            if invite['room_id'] == room['room_id']:
                del self._invites[key]
                self._emit(invite['to_id'], 'invitation_changed', invite_id=key)

    def _leave(self, profile_id, room, reason='left', actor_id=None):
        slot = next((s['slot'] for s in self._human_seats(room) if s['account_id'] == profile_id), None)
        _need(slot is not None, 'not_in_room', 'Bạn không thuộc phòng này.')
        if room['rank_party']:
            self._cancel_rank(profile_id, 'left')
        room['seats'][slot] = None
        room['locked'].discard(profile_id)
        self._membership.pop(profile_id, None)
        self._emit(profile_id, 'room_left', room_id=room['room_id'], reason=reason,
                   actor_id=profile_id if actor_id is None else actor_id)
        remaining = self._human_seats(room)
        if not remaining:
            self._delete_room(room)
            self._presence()
            return
        if room['owner_id'] == profile_id:
            room['owner_id'] = min(remaining, key=lambda s: (s['joined'], s['slot']))['account_id']
        self._changed(room, reason, profile_id, reset_ready=True)

    def leave(self, profile_id, generation):
        with self._guard:
            self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            self._waiting(room)
            self._leave_waiting(profile_id, room)

    def _leave_waiting(self, profile_id, room, reason='left'):
        if room['matched']:
            self.close_room(room['room_id'], reason='rank_waiting_cancelled')
        else:
            self._leave(profile_id, room, reason)

    def detach(self, profile_id, generation=None, reason='left'):
        """Trusted adapter exit after the shared runtime's leave barrier.

        Ordinary JSON leave remains waiting-only. A deliberate exit during
        selection cancels that selection; groups made by the queue are dissolved before
        battle without pretending that a match was played. During battle the
        surviving actors keep their frozen runtime IDs until end_battle.
        """
        with self._guard:
            self._peer(profile_id, generation, connected=False)
            room = self._rooms.get(self._membership.get(profile_id))
            if room is None:
                return None
            room_id = room['room_id']
            if room['matched'] and room['phase'] in ('waiting', 'selecting'):
                self.close_room(room_id, reason='rank_' + room['phase'] + '_cancelled')
                return None
            if room['phase'] == 'selecting':
                for key in ('clone_tanks', 'clone_tank_names', '_clone_resolved_selection_id'):
                    room['config'].pop(key, None)
                room.update(phase='waiting', selection_deadline=None, selection_id=None, start_claim=None,
                            locked=set(), runtime_ids=None, asset_state=self._new_asset_state())
                self._broadcast(room, 'selection_cancelled', account_id=profile_id,
                                reason=str(reason))
            self._leave(profile_id, room, str(reason))
            return self._public_room(self._rooms.get(room_id))

    def close_room(self, room_id, reason='closed'):
        """Trusted teardown; callers stop/settle any runtime before using it."""
        with self._guard:
            room = self._rooms.get(room_id)
            if room is None:
                return False
            if room['phase'] == 'selecting':
                self._broadcast(room, 'selection_cancelled', reason=str(reason))
            self._broadcast(room, 'room_left', reason=str(reason), actor_id=0)
            self._delete_room(room)
            self._presence()
            return True

    def _room_action(self, profile, request, *, bot=None):
        room = self._room_for(profile)
        self._waiting(room, casual=request['action'] not in ('leave',))
        action = request['action']
        if action == 'leave':
            self._leave_waiting(profile, room)
            return
        if room['rank_party']:
            _need(action not in ('team', 'add_bot', 'remove_bot', 'bot_policy', 'set_map'), 'rank_party_humans',
                  'Phòng đội chỉ có người chơi cùng đội. Đội trưởng chọn bản đồ khi tìm trận.')
            if action != 'ready':
                self._party_idle(room)
        if 'revision' in request:
            self._revision(room, request['revision'])
        if action == 'ready':
            seat = next(s for s in self._human_seats(room) if s['account_id'] == profile)
            seat['ready'] = request['ready']
            self._changed(room, 'ready', profile)
            return
        if action == 'team':
            target = request.get('account_id', profile)
            if target != profile:
                self._owner(profile, room)
            seat = next((s for s in self._human_seats(room) if s['account_id'] == target), None)
            _need(seat is not None, 'member_missing', 'Người chơi không còn trong phòng.')
            camp = request['camp']
            slot = request.get('slot')
            if slot is None:
                if seat['camp'] == camp:
                    return
                slot = self._empty_slot(room, camp)
            _need(slot in self._camp_slots(room, camp) and room['seats'][slot] is None,
                  'seat_unavailable', 'Vị trí đã có người hoặc bị khóa. Hãy chọn ô trống khác.')
            room['seats'][seat['slot']] = None
            seat.update(slot=slot, camp=request['camp'])
            room['seats'][slot] = seat
            self._changed(room, 'team', target, reset_ready=True)
            return
        self._owner(profile, room)
        if action in ('kick', 'remove_bot'):
            slot = request['slot']
            seat = room['seats'][slot]
            _need(seat is not None and seat['account_id'] == request['expected_account_id'],
                  'occupant_changed', 'Vị trí này đã đổi người. Hãy kiểm tra lại.')
            if action == 'remove_bot':
                _need(seat['kind'] == 'bot', 'not_a_bot', 'Vị trí này đang có người chơi.')
                room['seats'][slot] = None
                self._changed(room, 'bot_removed', profile, reset_ready=True)
            else:
                _need(seat['kind'] == 'human' and seat['account_id'] != profile,
                      'invalid_kick', 'Chỉ có thể mời người chơi khác ra khỏi phòng.')
                self._leave(seat['account_id'], room, 'kicked', profile)
        elif action == 'add_bot':
            slot = self._empty_slot(room, request['camp'])
            _need(slot is not None, 'room_full', f'Phe này đã đủ {self._team_size(room)} vị trí.')
            _need(isinstance(bot, dict) and bot.get('tank_level') == 1,
                  'bot_not_prepared', 'Server chưa chuẩn bị cấu hình bot.')
            room['seats'][slot] = self._bot(room, bot, slot)
            self._changed(room, 'bot_added', profile, reset_ready=True)
        elif action == 'bot_policy':
            room['config']['bot_ai_camps'][str(request['camp'])] = request['bot_ai']
            self._changed(room, 'bot_policy', profile, reset_ready=True)
        elif action == 'set_map':
            target_size = request.get('team_size', self._team_size(room))
            try:
                mapped = bot_setup.room_map_config(
                    request['mode'],
                    multiplayer=True,
                    exclude_map_id=room['config']['map_id'],
                    team_size=target_size,
                )
                bot_setup.validate_map_compatibility(
                    mapped['mode_key'],
                    bot_ai_allies=room['config']['bot_ai_camps'].get('1'),
                    bot_ai_enemies=room['config']['bot_ai_camps'].get('2'),
                    team_size=target_size,
                    multiplayer=True,
                    map_id=mapped['map_id'],
                )
            except ValueError as exc:
                raise RoomError('invalid_map', str(exc))
            camp1_humans = [s for s in room['seats'][:5] if s and s['kind'] == 'human']
            camp2_humans = [s for s in room['seats'][5:] if s and s['kind'] == 'human']
            _need(len(camp1_humans) <= target_size and len(camp2_humans) <= target_size,
                  'team_size_conflict',
                  f'Không thể chuyển sang {target_size}v{target_size} vì có phe đang có nhiều hơn {target_size} người chơi.')
            for camp, base in ((1, 0), (2, 5)):
                camp_seats = [s for s in room['seats'][base:base + 5] if s is not None]
                humans = [s for s in camp_seats if s['kind'] == 'human']
                bots = [s for s in camp_seats if s['kind'] == 'bot']
                kept = (humans + bots)[:target_size]
                for idx in range(5):
                    slot = base + idx
                    if idx < len(kept):
                        seat = kept[idx]
                        seat['slot'] = slot
                        seat['camp'] = camp
                        room['seats'][slot] = seat
                    else:
                        room['seats'][slot] = None
            room['config'].update(
                map_id=mapped['map_id'],
                mode=mapped['mode'],
                mode_key=mapped['mode_key'],
                name=mapped['name'],
                team_size=target_size,
                max_num=target_size * 2,
                tank_test=False,
                entertainment_mode=request.get('entertainment_mode') if 'entertainment_mode' in request else (
                    'happy' if mapped['map_id'] in (80, 81) else 'fireball' if mapped['map_id'] == 130 else None
                ),
            )
            self._changed(room, 'map_changed', profile, reset_ready=True)

    def _invite(self, profile, request):
        room = self._room_for(profile)
        self._waiting(room, casual=True)
        self._owner(profile, room)
        if 'revision' in request:
            self._revision(room, request['revision'])
        self._party_idle(room)
        target = self._peer(request['account_id'])
        _need(target['profile_id'] != profile and self._available(target), 'player_busy',
              'Người chơi đang bận hoặc không thể nhận lời mời.')
        camp = request.get('camp')
        self._join_slot(room, camp)
        existing = next((v for v in self._invites.values() if v['room_id'] == room['room_id']
                         and v['to_id'] == target['profile_id']), None)
        if existing:
            return
        _need(sum(v['to_id'] == target['profile_id'] for v in self._invites.values()) < 10,
              'invite_limit', 'Người chơi đang có nhiều lời mời. Hãy thử lại sau.')
        ident = 'inv-' + secrets.token_hex(12)
        self._invites[ident] = dict(invite_id=ident, room_id=room['room_id'], code=room['code'],
                                    from_id=profile, from_name=self._peers[profile]['public']['name'],
                                    to_id=target['profile_id'], to_generation=target['generation'],
                                    camp=camp, expires=self._clock() + INVITE_SECONDS,
                                    expires_at_ms=int((self._wall() + INVITE_SECONDS) * 1000))
        self._emit(target['profile_id'], 'invitation_changed', invite_id=ident)

    def _invitation_action(self, profile, generation, request):
        invite = self._invites.get(request['invite_id'])
        _need(invite is not None and invite['to_id'] == profile and invite['to_generation'] == generation
              and invite['expires'] > self._clock(), 'invite_expired', 'Lời mời đã hết hạn hoặc không thuộc phiên này.')
        if request['action'] == 'accept':
            self.join(profile, generation, invite['code'], invite['camp'])
        del self._invites[invite['invite_id']]
        self._emit(profile, 'invitation_changed', invite_id=invite['invite_id'])

    def open_rank_party(self, profile_id, generation):
        """One kind of party room for every mode; the captain picks the mode when searching."""
        config = bot_setup.room_map_config('pk_robo', multiplayer=True, team_size=PARTY_SIZE)
        return self.create(profile_id, generation, config, rank_party=True)

    def request_rank(self, profile_id, generation, team_size=None, ranked_match=False, mode=None, event=None):
        """team_size queues alone from the lobby; a room queues as the party it already is."""
        with self._guard:
            if profile_id in self._membership:
                self.enqueue_rank(profile_id, generation, team_size, ranked_match, mode, event)
            elif team_size is None and not ranked_match:  # The game's own rank button only opens a party room.
                self.open_rank_party(profile_id, generation)
            else:
                self.enqueue_solo(profile_id, generation, team_size, ranked_match, mode, event)

    def _rank_key(self, profile_id):
        """Who the queue lists this player under: the captain of their party, or themselves."""
        room = self._rooms.get(self._membership.get(profile_id))
        return room['owner_id'] if room and room['rank_party'] else profile_id

    def _party_idle(self, room):
        _need(not room['rank_party'] or (room['owner_id'] not in self._queue
                                         and room['owner_id'] not in self._reserved),
              'rank_party_queued', 'Đội đang tìm trận. Hãy hủy tìm trận trước.')

    def _rank_member(self, profile, now_season):
        peer = self._peer(profile)
        state = peer['private'].get('state', {})
        elo, season = state.get('elo'), state.get('season_id')
        if not _integer(elo, ranked.INITIAL_RATING, ranked.MAX_RATING):
            elo = ranked.INITIAL_RATING
        if not _integer(season, 1):
            season = now_season
        return dict(profile_id=profile, generation=peer['generation'], elo=elo, season_id=season)

    def _enqueue(self, profiles, *, room_id, team_size, ranked_match, mode, event):
        size = RANK_TEAM_SIZE if ranked_match else team_size or PARTY_SIZE
        mode = mode or ANY_MAP
        _need(mode == ANY_MAP or not ranked_match, 'rank_map', 'Đấu xếp hạng luôn chọn bản đồ ngẫu nhiên.')
        _need(not event or not ranked_match, 'rank_event', 'Sự kiện không tính điểm xếp hạng.')
        own_maps = bot_setup.EVENT_MAPS.get(event)
        _need(mode in (ANY_MAP, *own_maps) if own_maps
              else mode in bot_setup.RANDOM_POOLS or mode in bot_setup.PVP_MULTIPLAYER_MODES, 'invalid_map',
              'Bản đồ này không dùng để tìm trận.')
        try:
            bot_setup.resolve_mode(own_maps[0] if own_maps and mode == ANY_MAP else mode, multiplayer=True, team_size=size)
        except ValueError as exc:
            raise RoomError('invalid_map', str(exc))
        season = ranked.season_number(self._wall())
        now = self._clock()
        self._queue[profiles[0]] = dict(profile_id=profiles[0], room_id=room_id, ranked=ranked_match,
                                        team_size=size, mode=mode, event=event,
                                        queued=now, bots_at=now + BOT_WAIT_SECONDS,
                                        members=[self._rank_member(profile, season) for profile in profiles])
        for profile in profiles:
            self._peers[profile]['rank_notice'] = None
            self._emit(profile, 'queue_changed')
        self._presence()

    def enqueue_solo(self, profile_id, generation, team_size, ranked_match=False, mode=None, event=None):
        with self._guard:
            peer = self._peer(profile_id, generation)
            if profile_id in self._queue or profile_id in self._reserved:
                return
            _need(self._available(peer), 'player_busy', 'Hãy rời phòng hoặc trận hiện tại trước khi tìm trận.')
            self._enqueue([profile_id], room_id=None, team_size=team_size, ranked_match=ranked_match, mode=mode, event=event)

    def enqueue_rank(self, profile_id, generation, team_size=None, ranked_match=False, mode=None, event=None):
        with self._guard:
            self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            self._waiting(room)
            self._owner(profile_id, room)
            _need(room['rank_party'], 'rank_party_required', 'Hãy lập đội tìm trận từ Đấu trường.')
            if profile_id in self._queue or profile_id in self._reserved:
                return
            seats = self._human_seats(room)
            _need(all(seat['connected'] for seat in seats), 'rank_team_incomplete',
                  'Mọi người trong đội phải đang kết nối.')
            _need(ranked_match or len(seats) <= 2 * (team_size or PARTY_SIZE), 'rank_team_incomplete',
                  'Đấu 1v1 chỉ dành cho đội 1 hoặc 2 người.')
            seats.sort(key=lambda seat: (seat['account_id'] != profile_id, seat['slot']))
            self._enqueue([seat['account_id'] for seat in seats], room_id=room['room_id'],
                          team_size=team_size, ranked_match=ranked_match, mode=mode, event=event)

    def _rank_party_valid(self, party):
        if party['room_id'] is None:
            if self._peers.get(party['profile_id'], {}).get('status') != 'lobby':
                return False
        else:
            room = self._rooms.get(party['room_id'])
            if (not room or not room['rank_party'] or room['phase'] != 'waiting'
                    or room['owner_id'] != party['profile_id']):
                return False
        return all(self._membership.get(member['profile_id']) == party['room_id']
                   and (peer := self._peers.get(member['profile_id'])) is not None and peer['connected']
                   and peer['generation'] == member['generation'] for member in party['members'])

    def _rank_notice(self, profile_id, code, who, requeued=False):
        self._sequence += 1
        self._peers[profile_id]['rank_notice'] = dict(id=self._sequence, code=code, who=who, requeued=requeued)

    def _end_check(self, ident, blamed):
        """Undo a found match. blamed maps players to why; their party leaves the queue.

        Everyone else goes back with the waiting time they had and is told the reason.
        """
        reservation = self._reservations.pop(ident)
        code = next(iter(blamed.values()), None)
        for party in reservation['parties']:
            members = [member['profile_id'] for member in party['members']]
            guilty = [profile for profile in members if profile in blamed]
            requeued = not guilty and self._rank_party_valid(party)
            if requeued:
                self._queue[party['profile_id']] = party
            for profile in members:
                self._reserved.pop(profile, None)
                if code:
                    self._rank_notice(profile, blamed.get(profile) or (blamed[guilty[0]] if guilty else code),
                                      'you' if profile in blamed else 'party' if guilty else 'other', requeued)
                self._emit(profile, 'queue_changed')

    def _cancel_rank(self, profile_id, reason='cancelled'):
        queued = self._queue.pop(self._rank_key(profile_id), None)
        ident = self._reserved.get(profile_id)
        if queued:
            for member in queued['members']:
                if member['profile_id'] != profile_id:
                    self._rank_notice(member['profile_id'], reason, 'party')
                self._emit(member['profile_id'], 'queue_changed')
        if ident in self._reservations:
            self._end_check(ident, {profile_id: 'declined' if reason == 'cancelled' else reason})
        elif not queued:
            return False
        self._presence()
        return True

    def cancel_rank(self, profile_id, generation):
        with self._guard:
            self._peer(profile_id, generation)
            _need(self._rank_key(profile_id) == profile_id, 'owner_required', 'Chỉ chủ phòng được hủy tìm trận.')
            return self._cancel_rank(profile_id)

    def _match_queue(self):
        """Reserve both teams of every possible match and ask their players to accept."""
        pools = defaultdict(list)
        now, season = self._clock(), ranked.season_number(self._wall())
        for party in self._queue.values():
            pools[_queue_kind(party)].append(party)
            season = max(season, *(member['season_id'] for member in party['members']))
        found = [match for pending in pools.values() for match in _rank_teams(pending, season, now)]
        for parties, sides in found:
            ident = 'rank-' + secrets.token_hex(12)
            reservation = dict(parties=parties, sides=sides, season_id=season, team_size=parties[0]['team_size'],
                               ranked=parties[0]['ranked'], claimed=None,
                               deadline=now + READY_CHECK_SECONDS, accepted=set())
            self._reservations[ident] = reservation
            for party in parties:
                self._queue.pop(party['profile_id'])
            for profile in _rank_members(reservation):
                self._reserved[profile] = ident
                self._peers[profile]['rank_notice'] = None
                # A page from before the ready check cannot answer; it joins at once, as it always did.
                if not self._peers[profile]['ready_check']:
                    reservation['accepted'].add(profile)
                self._emit(profile, 'queue_changed')
        if found:
            self._presence()

    def claim_rank_groups(self, profile_id=None, generation=None):
        """Matches everyone accepted, each handed out once for create_match."""
        with self._guard:
            self._sweep()
            if profile_id is not None:
                self._peer(profile_id, generation)
            if profile_id is None or self._rank_key(profile_id) in self._queue:
                self._match_queue()
            result = []
            for ident, reservation in self._reservations.items():
                accounts = _rank_members(reservation)
                if (reservation['claimed'] is not None or len(reservation['accepted']) < len(accounts)
                        or profile_id is not None and profile_id not in accounts):
                    continue
                reservation['claimed'] = self._clock()
                result.append(dict(reservation_id=ident, account_ids=accounts, coordinator_id=accounts[0]))
            return result

    def answer_rank(self, profile_id, generation, check_id, accept):
        with self._guard:
            self._peer(profile_id, generation)
            reservation = self._reservations.get(check_id)
            _need(reservation is not None and self._reserved.get(profile_id) == check_id,
                  'check_expired', 'Lượt ghép trận này đã kết thúc.')
            if not accept:
                self._end_check(check_id, {profile_id: 'declined'})
                self._presence()
            elif profile_id not in reservation['accepted']:
                reservation['accepted'].add(profile_id)
                for member in _rank_members(reservation):
                    self._emit(member, 'queue_changed')

    def _seat_match(self, room, sides, parties):
        """Move the queued people into the room of their match and open the tank selection."""
        room['owner_id'] = parties[0]['profile_id']
        for base, side in zip((0, 5), sides):
            for slot, member in enumerate(side, base):
                room['seats'][slot] = self._human(self._peer(member['profile_id'], member['generation']), slot)

    def take_waits(self):
        with self._guard:
            waits = list(self.finished_waits)
            self.finished_waits.clear()
            return waits

    def _expected_wait(self, party):
        hours = self.expected_waits.get((party['team_size'], match_waits.kind(party['ranked'], party['event'])))
        return hours[datetime.fromtimestamp(self._wall(), match_waits.VN).hour] if hours else None

    def _open_match(self, room, parties, *, waited=True):
        for party in parties:
            if waited:
                self.finished_waits.extend([(int(self._wall() * 1000), party['team_size'],
                                             match_waits.kind(party['ranked'], party['event']),
                                             int((self._clock() - party['queued']) * 1000))] * len(party['members']))
            if party['room_id']:
                self._delete_room(self._rooms[party['room_id']])
        self._rooms[room['room_id']] = room
        for seat in self._human_seats(room):
            self._membership[seat['account_id']] = room['room_id']
            self._emit(seat['account_id'], 'queue_changed')
        self._enter_selection(room, 60)
        return self._public_room(room)

    def create_match(self, reservation_id):
        with self._guard:
            reservation = self._reservations.get(reservation_id)
            _need(reservation is not None, 'reservation_expired', 'Lượt ghép rank đã thay đổi.')
            parties = reservation['parties']
            _need(all(self._rank_party_valid(party) for party in parties), 'reservation_expired',
                  'Đội hình đã thay đổi trong lúc ghép rank.')
            _need(len(reservation['accepted']) == len(_rank_members(reservation)), 'check_pending',
                  'Chưa đủ người chấp nhận trận.')
            config = bot_setup.room_map_config(_shared_map(parties), multiplayer=True, team_size=reservation['team_size'])
            if reservation['ranked']:
                config.update(name='Đấu rank', rank_season_id=reservation['season_id'])
            elif parties[0]['event']:
                config['entertainment_mode'] = parties[0]['event']
            room = self._new_room(config, ranked=reservation['ranked'])
            room['matched'] = True
            self._seat_match(room, reservation['sides'], parties)
            del self._reservations[reservation_id]
            for profile in _rank_members(reservation):
                self._reserved.pop(profile)
            return self._open_match(room, parties)

    def release_rank_group(self, reservation_id):
        with self._guard:
            if reservation_id not in self._reservations:
                return False
            self._end_check(reservation_id, {})
            self._presence()
            return True

    def waiting_party(self, profile_id):
        """What the captain is queueing for, so the caller can prepare bots for rank_bots."""
        with self._guard:
            party = self._queue.get(profile_id)
            _need(party is not None, 'not_queued', 'Bạn không còn trong hàng chờ tìm trận.')
            return dict(team_size=party['team_size'], mode=_shared_map(self._bot_company(party)),
                        **dict(entertainment_mode=party['event']) if party['event'] else {})

    def _bot_company(self, own):
        """own, then everyone waiting for the same kind of match who agrees on a map with those before."""
        company, maps = [own], _party_maps(own)
        for party in sorted(self._queue.values(), key=lambda party: party['queued']):
            if (party is not own and _queue_kind(party) == _queue_kind(own)
                    and maps & _party_maps(party)):
                company.append(party)
                maps &= _party_maps(party)
        return company

    def bots_due(self, profile_id, generation):
        """Has this captain waited long enough for bots? Says so once, then again after a pause."""
        with self._guard:
            self._peer(profile_id, generation)
            party, now = self._queue.get(profile_id), self._clock()
            if party is None or now < party['bots_at']:
                return False
            party['bots_at'] = now + BOT_RETRY_SECONDS
            return True

    def rank_bots(self, profile_id, generation, config, bots, *, others=False):
        """Stop waiting: an ordinary match in which bots take every free seat.

        others also brings the rest of the same queue along, as teammates while there is room.
        """
        with self._guard:
            self._peer(profile_id, generation)
            self.waiting_party(profile_id)
            own = self._queue[profile_id]
            size = own['team_size']
            waiting = [party for party in self._bot_company(own)[1:] if others
                       and (config.get('mode_key') is None or config['mode_key'] in _party_maps(party))]
            sides, parties = [own['members'][:size], own['members'][size:]], [own]
            for party in waiting:
                side = next((side for side in sides if len(side) + len(party['members']) <= size), None)
                if side is not None and self._rank_party_valid(party):
                    side += party['members']
                    parties.append(party)
            _need(self._rank_party_valid(own), 'reservation_expired', 'Đội hình vừa thay đổi. Hãy thử lại.')
            room = self._new_room(dict(config, team_size=size))
            room['matched'] = len(parties) > 1
            self._seat_match(room, sides, parties)
            camps = [dict(bot, camp=1 if bot.get('side') == 'allies' else 2) for bot in bots or ()]
            self._fill_bots(room, [bot for camp, side in enumerate(sides, 1)
                                   for bot in [bot for bot in camps if bot['camp'] == camp][:size - len(side)]])
            _need(all(room['seats'][base + slot] for base in (0, 5) for slot in range(size)), 'bot_not_prepared',
                  'Server chưa chuẩn bị đủ bot.')
            for party in parties:
                del self._queue[party['profile_id']]
            return self._open_match(room, parties, waited=others)

    def set_rank_policies(self, room_id, policies):
        """Trusted coordinator publishes both human camps' ranked AI policy.

        Read ratings from the room's trusted member snapshots before calling.
        Public room requests cannot select or override ranked difficulty.
        """
        with self._guard:
            room = self._rooms.get(room_id)
            _need(room is not None, 'room_missing', 'Không tìm thấy phòng rank.')
            _need(room['ranked'], 'ranked_required', 'Thao tác này chỉ áp dụng cho phòng rank.')
            self._waiting(room)
            _need(isinstance(policies, dict) and set(policies) == {'1', '2'}
                  and all(value in POLICIES for value in policies.values()),
                  'invalid_policy', 'Cần AI hợp lệ cho cả hai phe rank.')
            if room['config']['bot_ai_camps'] != policies:
                room['config']['bot_ai_camps'] = deepcopy(policies)
                self._changed(room, 'bot_policy')
            return self._public_room(room)

    def begin_selection(self, profile_id, generation, seconds=60):
        with self._guard:
            self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            self._owner(profile_id, room)
            self._waiting(room)
            _need(not room['rank_party'], 'rank_party_waiting', 'Hãy bấm Tìm trận để ghép với đội khác.')
            humans = self._human_seats(room)
            limit = self._team_size(room)
            camp1 = [s for s in room['seats'][:5] if s]
            camp2 = [s for s in room['seats'][5:] if s]
            _need(camp1 and camp2, 'empty_team',
                  'Mỗi phe cần ít nhất một người hoặc bot để bắt đầu.')
            _need(len(camp1) <= limit and len(camp2) <= limit, 'team_size_conflict',
                  f'Mỗi phe chỉ được tối đa {limit} xe cho chế độ {limit}v{limit}.')
            mode_key = room['config'].get('mode_key') or bot_setup.mode_for_map_id(room['config']['map_id'])
            _need(mode_key is not None and room['config']['map_id'] in bot_setup.BOT_MAPS,
                  'invalid_map', 'Bản đồ hiện tại không hợp lệ để bắt đầu trận.')
            try:
                bot_setup.validate_map_compatibility(
                    mode_key,
                    bot_ai_allies=room['config']['bot_ai_camps'].get('1'),
                    bot_ai_enemies=room['config']['bot_ai_camps'].get('2'),
                    team_size=limit,
                    multiplayer=True,
                    map_id=room['config']['map_id'],
                )
            except ValueError as exc:
                raise RoomError('invalid_map', str(exc))
            _need(all(s['connected'] and s['ready'] for s in humans), 'players_not_ready',
                  'Hãy chờ tất cả người chơi sẵn sàng.')
            _need(type(seconds) in (int, float) and 1 <= seconds <= 60, 'invalid_deadline', 'Thời gian chọn xe không hợp lệ.')
            self._enter_selection(room, seconds)
            return self._public_room(room)

    def _enter_selection(self, room, seconds):
        for key in ('clone_tanks', 'clone_tank_names', '_clone_resolved_selection_id'):
            room['config'].pop(key, None)
        room.update(phase='selecting', selection_deadline=self._clock() + seconds,
                    selection_id=secrets.token_hex(12), start_claim=None, match_messages=[], chat_times={},
                    locked=set(), runtime_ids=self._runtime_ids(room),
                    asset_state=self._new_asset_state())
        for seat in self._human_seats(room):
            seat['ready'] = False
        self._changed(room, 'selection_started', room['owner_id'])
        self._broadcast(room, 'selection_started')

    def _settle_clone(self, room):
        """Đấu Nhân Bản: count the votes while there is still time to see the result."""
        config = room['config']
        if (room['phase'] != 'selecting' or config.get('entertainment_mode') != 'clone' or config.get('clone_tanks')
                or self._clock() < room['selection_deadline'] - CLONE_SETTLE_SECONDS):
            return
        from bangbang.gameplay.modes.entertainment.clone_mode import apply_room_clone
        apply_room_clone(room)
        for seat in self._human_seats(room):
            room['locked'].add(seat['account_id'])
            seat['ready'] = True
        self._changed(room, 'clone_settled')
        self._broadcast(room, 'selection_all_locked')

    def select(self, profile_id, generation, *, public=None, private=None, appearance=False):
        with self._guard:
            peer = self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            self._settle_clone(room)
            locked = profile_id in room['locked']
            _need(room['phase'] == 'selecting' and not room['start_claim']
                  and (not locked or appearance) and self._clock() < room['selection_deadline'],
                  'selection_locked', 'Lượt chọn xe đã được khóa.')
            chosen_tank = (public or {}).get('tank_id') or (private or {}).get('state', {}).get('tank_id')
            seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
            if locked:
                # A locked player may only change the skin of the locked tank.
                clones = room['config'].get('clone_tanks') or {}
                _need(int(chosen_tank or 0) == int(clones.get(str(seat['camp'])) or peer['public'].get('tank_id') or 0),
                      'selection_locked', 'Đã chốt xe; chỉ có thể đổi skin.')
            _need(not is_retired_tank(chosen_tank), 'invalid_tank', 'Tank này đã ngừng hoạt động.')
            if room['config'].get('entertainment_mode') == 'firepower' and chosen_tank:
                taken = {
                    int((other.get('public') or {}).get('tank_id') or (other.get('private') or {}).get('tank_id') or 0)
                    for other in room['seats']
                    if other and other['camp'] == seat['camp']
                    and not (other['kind'] == 'human' and other['account_id'] == profile_id)
                }
                _need(int(chosen_tank) not in taken, 'duplicate_tank', 'Trong Đấu Hỏa Lực, đồng đội không được chọn trùng tank.')
            if public is not None:
                peer['public'] = _merge_public(profile_id, peer['public'], public)
            if private is not None:
                peer['private'] = deepcopy(private)
            seat.update(public=deepcopy(peer['public']), private=deepcopy(peer['private']))
            self._changed(room, 'selection_changed', profile_id)
            self._broadcast(room, 'selection_changed', account_id=profile_id, locked=locked)
            return self._public_room(room)

    def lock(self, profile_id, generation):
        with self._guard:
            self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            _need(room['phase'] == 'selecting' and not room['start_claim']
                  and self._clock() < room['selection_deadline'], 'selection_locked', 'Phòng đã khóa chọn xe.')
            if profile_id not in room['locked']:
                room['locked'].add(profile_id)
                next(s for s in self._human_seats(room) if s['account_id'] == profile_id)['ready'] = True
                self._changed(room, 'selection_locked', profile_id)
                self._broadcast(room, 'selection_changed', account_id=profile_id, locked=True)
                if all(s['account_id'] in room['locked'] for s in self._human_seats(room)):
                    clone = room['config'].get('entertainment_mode') == 'clone'
                    cut = self._clock() + (CLONE_SETTLE_SECONDS if clone else ALL_LOCKED_SECONDS)
                    if room['selection_deadline'] > cut:
                        room['selection_deadline'] = cut
                    self._changed(room, 'selection_all_locked', profile_id)
                    self._broadcast(room, 'selection_all_locked')
                    self._settle_clone(room)
            return self._public_room(room)

    def _selection_done(self, room):
        # Locking no longer starts at once: the (possibly shortened) countdown
        # always runs out so locked players can pick a skin.
        return room['phase'] == 'selecting' and self._clock() >= room['selection_deadline']

    def selection_done(self, room_id):
        with self._guard:
            room = self._rooms.get(room_id)
            return bool(room and self._selection_done(room))

    def claim_selection_starts(self, profile_id=None, generation=None):
        started = time.perf_counter()
        with self._guard:
            self._sweep()
            if profile_id is not None:
                self._peer(profile_id, generation)
            result = []
            for room in self._rooms.values():
                connected = sorted((s for s in self._human_seats(room) if s['connected']),
                                   key=lambda s: (s['account_id'] != room['owner_id'], s['joined'], s['slot']))
                if not connected or room['start_claim'] or not self._selection_done(room):
                    continue
                ready_started = time.perf_counter()
                ready = self._assets_ready(room)
                perf.observe('hub.assets_ready_ms', (time.perf_counter() - ready_started) * 1000)
                if not ready:
                    continue
                coordinator = connected[0]['account_id']
                if profile_id is not None and profile_id != coordinator:
                    continue
                claim = dict(room_id=room['room_id'], coordinator_id=coordinator,
                             claim_id='start-' + secrets.token_hex(12))
                room['start_claim'] = claim
                result.append(deepcopy(claim))
            perf.observe('hub.claim_starts_ms', (time.perf_counter() - started) * 1000)
            perf.gauge('hub.rooms', len(self._rooms))
            perf.gauge('hub.peers', len(self._peers))
            return result

    def release_selection_claim(self, room_id, claim_id):
        with self._guard:
            room = self._rooms.get(room_id)
            if room and room['start_claim'] and room['start_claim']['claim_id'] == claim_id:
                room['start_claim'] = None
                return True
            return False

    def prepare_battle(self, room_id, claim_id=None):
        with self._guard:
            room = self._rooms.get(room_id)
            _need(room is not None and self._selection_done(room), 'selection_pending', 'Phòng chưa hoàn tất chọn xe.')
            if claim_id is not None:
                _need(room['start_claim'] and room['start_claim']['claim_id'] == claim_id,
                      'start_claim_changed', 'Lượt bắt đầu trận đã thay đổi.')
            if room['config'].get('entertainment_mode') == 'clone':
                from bangbang.gameplay.modes.entertainment.clone_mode import apply_room_clone
                apply_room_clone(room)
            return self._room_data(room)

    def start_battle(self, room_id, claim_id=None):
        with self._guard:
            room = self._rooms.get(room_id)
            _need(room is not None and self._selection_done(room), 'selection_pending', 'Phòng chưa hoàn tất chọn xe.')
            if claim_id is not None:
                _need(room['start_claim'] and room['start_claim']['claim_id'] == claim_id,
                      'start_claim_changed', 'Lượt bắt đầu trận đã thay đổi.')
            if room['config'].get('entertainment_mode') == 'clone':
                from bangbang.gameplay.modes.entertainment.clone_mode import apply_room_clone
                apply_room_clone(room)
            room.update(phase='battle', battle_human_count=len(self._human_seats(room)),
                        start_claim=None, asset_state=self._new_asset_state())
            self._changed(room, 'battle_started')
            self._broadcast(room, 'battle_started')
            return self._room_data(room)

    def end_battle(self, room_id):
        with self._guard:
            room = self._rooms.get(room_id)
            if room is None:
                return None
            for key in ('clone_tanks', 'clone_tank_names', '_clone_resolved_selection_id'):
                room['config'].pop(key, None)
            room.update(phase='waiting', selection_deadline=None, selection_id=None, start_claim=None,
                        locked=set(), runtime_ids=None, asset_state=self._new_asset_state())
            for seat in list(self._human_seats(room)):
                if not seat['connected']:
                    self._leave(seat['account_id'], room, 'disconnected')
                    if room_id not in self._rooms:
                        return None
            self._changed(room, 'battle_ended', reset_ready=True)
            self._broadcast(room, 'battle_ended')
            return self._public_room(room)

    def _runtime_ids(self, room):
        seats = [s for s in room['seats'] if s]
        seats.sort(key=lambda s: (s['account_id'] != room['owner_id'], s['slot']))
        return {s['account_id']: index + 1 for index, s in enumerate(seats)}

    def _public_room(self, room):
        if room is None:
            return None
        seats = []
        for slot, seat in enumerate(room['seats']):
            common = dict(slot=slot, camp=1 if slot < 5 else 2, kind='empty', account_id=0,
                          name='', level=0, avatar_id=0, tank_id=0, tank_level=0, external_id=0,
                          ready=False, connected=False)
            if seat:
                common.update(seat['public'], kind=seat['kind'], ready=seat['ready'], connected=seat['connected'])
            seats.append(common)
        config = room['config']
        mode_key = config.get('mode_key') or bot_setup.mode_for_map_id(config['map_id']) or ''
        return dict(room_id=room['room_id'], code=room['code'], owner_id=room['owner_id'],
                    revision=room['revision'], phase=room['phase'], ranked=room['ranked'], rank_party=room['rank_party'],
                    map_id=config['map_id'], mode=config['mode'], mode_key=mode_key,
                    team_size=self._team_size(room), name=config['name'],
                    room_type=config['room_type'], bot_ai_camps=deepcopy(config['bot_ai_camps']),
                    entertainment_mode=config.get('entertainment_mode'),
                    clone_tanks=deepcopy(config.get('clone_tanks')),
                    clone_tank_names=deepcopy(config.get('clone_tank_names')),
                    seats=seats, human_count=sum(s['kind'] == 'human' for s in seats),
                    battle_human_count=room.get('battle_human_count') if room['phase'] == 'battle' else None,
                    bot_count=sum(s['kind'] == 'bot' for s in seats),
                    asset_phase=(room.get('asset_state') or {}).get('phase', 'idle'))

    def _room_data(self, room):
        result = self._public_room(room)
        ids = room['runtime_ids'] or self._runtime_ids(room)
        owner_camp = next(s['camp'] for s in self._human_seats(room) if s['account_id'] == room['owner_id'])
        members, bots = [], []
        for seat in room['seats']:
            if not seat:
                continue
            common = dict(account_id=seat['account_id'], object_id=ids[seat['account_id']],
                          camp=seat['camp'], slot=seat['slot'], connected=seat['connected'])
            if seat['kind'] == 'human':
                members.append(dict(common, profile_id=seat['account_id'], public=deepcopy(seat['public']),
                                    private=deepcopy(seat['private'])))
            else:
                bot = deepcopy(seat['private'])
                bot.update(common, side='allies' if seat['camp'] == owner_camp else 'enemies')
                bots.append(bot)
        config = deepcopy(room['config'])
        config.update(owner_id=room['owner_id'], camp=owner_camp, state=int(room['phase'] != 'waiting'))
        result.update(host_id=room['owner_id'], config=config, members=members, bots=bots,
                      locked_ids=sorted(room['locked']), selection_deadline=room['selection_deadline'],
                      selection_id=room['selection_id'],
                      selection_remaining_ms=max(0, int((room['selection_deadline'] - self._clock()) * 1000))
                      if room['selection_deadline'] is not None else 0,
                      start_claimed=deepcopy(room['start_claim']))
        return result

    def room_data(self, room_id):
        with self._guard:
            room = self._rooms.get(room_id)
            return self._room_data(room) if room else None

    def room_for(self, profile_id, generation=None):
        with self._guard:
            if generation is not None:
                self._peer(profile_id, generation)
            room = self._rooms.get(self._membership.get(profile_id))
            return self._room_data(room) if room else None

    def list_rooms(self):
        with self._guard:
            return [self._public_room(room) for _, room in sorted(self._rooms.items())
                    if room['phase'] == 'waiting' and not (room['ranked'] or room['rank_party'])]

    def _sweep(self):
        now = self._clock()
        for key, invitation in list(self._invites.items()):
            if invitation['expires'] <= now or invitation['room_id'] not in self._rooms:
                del self._invites[key]
                self._emit(invitation['to_id'], 'invitation_changed', invite_id=key)
        for key, party in list(self._queue.items()):
            if not self._rank_party_valid(party):
                del self._queue[key]
                for member in party['members']:
                    self._emit(member['profile_id'], 'queue_changed')
        for ident, reservation in list(self._reservations.items()):
            silent = set(_rank_members(reservation)) - reservation['accepted']
            if silent and now >= reservation['deadline'] + READY_CHECK_GRACE:
                self._end_check(ident, dict.fromkeys(silent, 'timeout'))
                self._presence()
            elif reservation['claimed'] is not None and now - reservation['claimed'] > 30:
                self.release_rank_group(ident)
        for room in self._rooms.values():
            if room['phase'] not in ('selecting', 'battle'):
                continue
            self._settle_clone(room)
            state = room.get('asset_state') or {}
            if (room['phase'] == 'selecting' and state.get('prepared')
                    and state.get('deadline') is not None and now >= state['deadline']
                    and state.get('phase') in ('preparing', 'ready_check')):
                self._assets_ready(room)
            for seat in self._human_seats(room):
                if (not seat['connected'] and seat['disconnected_at'] is not None
                        and not seat['grace_reported'] and now - seat['disconnected_at'] >= self.reconnect_grace):
                    seat['grace_reported'] = True
                    self._broadcast(room, 'peer_grace_expired', account_id=seat['account_id'])

    def _match_chat(self, profile, request):
        room = self._room_for(profile)
        now = self._clock()
        _need(room['selection_id'] == request['match_id'] and
              (room['phase'] == 'battle' or self._selection_done(room)),
              'wrong_match', 'Kênh chat chưa mở hoặc trận đã kết thúc.')
        times = room['chat_times']
        _need(now - times.get(profile, -1) >= .6, 'rate_limit', 'Bạn gửi tin nhắn quá nhanh.')
        times[profile] = now
        seat = next(s for s in self._human_seats(room) if s['account_id'] == profile)
        camp = seat['camp'] if request['channel'] == 'team' else 0
        messages = room['match_messages']
        messages.append(dict(camp=camp, name=seat['public']['name'], text=request['text'].strip()))
        del messages[:-20]
        for recipient in self._human_seats(room):
            if not camp or recipient['camp'] == camp:
                self._emit(recipient['account_id'], 'match_message', room_id=room['room_id'])

    def _match_snapshot(self, room, profile, result):
        state = self._asset_state(room)
        seat = next(s for s in self._human_seats(room) if s['account_id'] == profile)
        result['match'] = dict(id=room['selection_id'], progress=dict(state.get('progress', {})),
                               messages=[m.copy() for m in room['match_messages']
                                         if not m['camp'] or m['camp'] == seat['camp']][-8:])

    def _warm_assets(self, room, profile, result):
        """Start downloads while people wait: the map, this player's tank and confirmed tanks.

        Other players' tanks stay out until locked, so this never reveals a pick.
        Never reuse it as the final readiness generation.
        """
        if room['phase'] not in ('waiting', 'selecting') or self._asset_state(room)['prepared']:
            return
        from bangbang.services import asset_manifest
        players = [a for a in self._battle_participants(room)
                   if a['object_id'] == profile or a['object_id'] in room['locked']]
        try:
            result['warmup'] = deepcopy(asset_manifest.RESOLVER.requirements(room['config'], players))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            pass

    def _queue_snapshot(self, peer):
        profile, now = peer['profile_id'], self._clock()
        party = self._queue.get(self._rank_key(profile))
        check = self._reservations.get(self._reserved.get(profile))
        searching = dict.fromkeys(bot_setup.TEAM_SIZES, 0)
        searching_ranked = 0
        searching_events = {}
        for other in self._queue.values():
            if other['event']:
                sizes = searching_events.setdefault(other['event'], {})
                sizes[other['team_size']] = sizes.get(other['team_size'], 0) + len(other['members'])
            elif other['ranked']:
                searching_ranked += len(other['members'])
            else:
                searching[other['team_size']] += len(other['members'])
        result = dict(active=bool(party or check), status='reserved' if check else 'waiting' if party else 'idle',
                      wait_remaining_ms=0, searching=searching, searching_ranked=searching_ranked,
                      searching_events=searching_events,
                      captain=self._rank_key(profile) == profile)
        if check:
            party = next(party for party in check['parties']
                         if any(member['profile_id'] == profile for member in party['members']))
            # Own team first, and the player first in it.
            ids = [sorted((member['profile_id'] for member in side), key=lambda account: account != profile)
                   for side in sorted(check['sides'], key=lambda side: all(member['profile_id'] != profile for member in side))]
            result['check'] = dict(
                id=self._reserved[profile], accepted=profile in check['accepted'],
                seconds=READY_CHECK_SECONDS, remaining_ms=max(0, int((check['deadline'] - now) * 1000)),
                teams=[[account in check['accepted'] for account in side] for side in ids],
                players=[[{key: self._peers[account]['public'][key] for key in ('name', 'avatar_id')} for account in side]
                         for side in ids])
        if party:
            result.update(team_size=party['team_size'], ranked=party['ranked'], mode=party['mode'],
                          entertainment_mode=party['event'], party=len(party['members']),
                          expected_ms=self._expected_wait(party),
                          waited_ms=max(0, int((now - party['queued']) * 1000)))
        if peer['rank_notice']:
            result['notice'] = dict(peer['rank_notice'])
        return result

    def _snapshot(self, peer, request_id='', action='status', ok=True, error=None):
        started = time.perf_counter()
        profile = peer['profile_id']
        room = self._rooms.get(self._membership.get(profile))
        online = []
        for account, other in sorted(self._peers.items()):
            if other['connected']:
                item = {k: v for k, v in other['public'].items() if k in ('account_id', 'name', 'level', 'avatar_id')}
                item.update(status=self._status(other), room_id=self._membership.get(account),
                            can_invite=self._available(other) and account != profile)
                online.append(item)
        invites = [{k: deepcopy(v) for k, v in inv.items() if k in
                    ('invite_id', 'room_id', 'code', 'from_id', 'from_name', 'camp', 'expires_at_ms')}
                   for inv in self._invites.values() if inv['to_id'] == profile and inv['to_generation'] == peer['generation']]
        queue = self._queue_snapshot(peer)
        result = dict(v=VERSION, request_id=request_id, action=action, ok=bool(ok), room=self._public_room(room),
                      online=online, invites=invites, queue=queue, server_time_ms=int(self._wall() * 1000))
        if room is not None:
            state = room.get('asset_state') or {}
            if room.get('selection_id') and room['phase'] in ('selecting', 'battle'):
                self._match_snapshot(room, profile, result)
            self._warm_assets(room, profile, result)
            requirements = state.get('requirements')
            if state.get('prepared') and requirements is not None:
                payload = dict(requirements)
                payload.update(phase=state.get('phase', 'idle'),
                               prep=state.get('prep', ''),
                               deadline_ms=int(state.get('timeout_ms') or 0),
                               required=sorted(state.get('required') or ()),
                               ready=sorted(state.get('ready') or ()),
                               timed_out=bool(state.get('timed_out')),
                               deadline_remaining_ms=max(0, int(((state.get('deadline') or self._clock())
                                                                 - self._clock()) * 1000))
                               if state.get('deadline') is not None else 0)
                result['assets'] = payload
        if error is not None:
            result['error'] = dict(code=error.code, message=str(error))
        perf.observe('hub.snapshot_ms', (time.perf_counter() - started) * 1000)
        perf.gauge('hub.online_peers', len(online))
        perf.incr('hub.snapshots')
        return result

    def snapshot(self, profile_id, generation, request_id='', action='status'):
        with self._guard:
            self._sweep()
            return self._snapshot(self._peer(profile_id, generation), request_id, action)

    def drain(self, profile_id, generation, limit=MAX_PEER_EVENTS):
        with self._guard:
            self._sweep()
            peer = self._peer(profile_id, generation)
            result = []
            if peer['needs_resync']:
                result.append(dict(kind='resync_required'))
                peer['needs_resync'] = False
            for _ in range(min(max(int(limit), 0), MAX_PEER_EVENTS)):
                if not peer['events']:
                    break
                result.append(peer['events'].popleft())
            return result

    def command(self, profile_id, generation, request, *, config=None, bots=None, bot=None):
        requested = time.perf_counter()
        request = validate_request(request)
        with self._guard:
            perf.observe('hub.command_lock_ms', (time.perf_counter() - requested) * 1000)
            self._sweep()
            peer = self._peer(profile_id, generation)
            action, ident = request['action'], request['request_id']
            digest = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            previous = peer['requests'].get(ident)
            if previous:
                if previous['digest'] != digest:
                    return self._snapshot(peer, ident, action, False,
                                          RoomError('request_id_reused', 'Mã yêu cầu đã dùng cho thao tác khác.'))
                error = RoomError(previous['error']['code'], previous['error']['message']) if previous.get('error') else None
                return self._snapshot(peer, ident, action, previous['ok'], error)
            error = None
            try:
                if action in ('status', 'subscribe', 'online'):
                    peer['ready_check'] = request.get('ready_check', peer['ready_check'])
                elif action == 'match_chat':
                    self._match_chat(profile_id, request)
                elif action == 'asset_progress':
                    room = self._room_for(profile_id)
                    state = self._asset_state(room)
                    _need(room['phase'] == 'selecting' and state.get('config') == request['config']
                          and profile_id in state['required'], 'stale_asset_readiness', 'Lượt tải đã thay đổi.')
                    progress = state.setdefault('progress', {})
                    if request['percent'] > progress.get(profile_id, 0):
                        progress[profile_id] = request['percent']
                        self._broadcast(room, 'load_progress')
                elif action == 'asset_hello':
                    self.asset_hello(profile_id, generation, request['protocol'])
                elif action == 'battle_ready':
                    self.battle_ready(profile_id, generation, request['manifest'],
                                      request['config'], request['ready'])
                elif action == 'create':
                    self.create(profile_id, generation, config, bots or ())
                elif action == 'join':
                    self.join(profile_id, generation, request['code'], request.get('camp'))
                elif action in ('leave', 'ready', 'team', 'kick', 'remove_bot', 'add_bot', 'bot_policy', 'set_map'):
                    self._room_action(profile_id, request, bot=bot)
                elif action == 'invite':
                    self._invite(profile_id, request)
                elif action in ('accept', 'decline'):
                    self._invitation_action(profile_id, generation, request)
                elif action == 'rank_queue':
                    self.request_rank(profile_id, generation, request.get('team_size'), request.get('ranked', False),
                                      request.get('mode'), request.get('entertainment_mode'))
                elif action == 'rank_party':
                    self.open_rank_party(profile_id, generation)
                elif action == 'rank_cancel':
                    self.cancel_rank(profile_id, generation)
                elif action == 'rank_bots':
                    self.rank_bots(profile_id, generation, config, bots)
                elif action in ('rank_accept', 'rank_decline'):
                    self.answer_rank(profile_id, generation, request['check_id'], action == 'rank_accept')
            except RoomError as exc:
                error = exc
            result = self._snapshot(peer, ident, action, error is None, error)
            cached = dict(digest=digest, ok=result['ok'])
            if error:
                cached['error'] = result['error']
            peer['requests'][ident] = cached
            while len(peer['requests']) > 64:
                peer['requests'].popitem(last=False)
            return result


HUB = RoomHub()
