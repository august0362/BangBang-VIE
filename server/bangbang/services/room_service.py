"""Authoritative small-server room membership and HTML5 rooms-v1 protocol.

This module owns only process-local coordination. It never opens a database,
sends a socket, ticks an arena, or accepts player combat statistics from JSON.
Authenticated GATE owner threads supply trusted peer/bot snapshots and drain
their own control queues. A separate shared-match owner runs each battle once.
"""
from __future__ import annotations

from collections import OrderedDict, defaultdict, deque
from copy import deepcopy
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
# Once every human has locked, the countdown is cut to this many seconds
# (if more remain) so players can still pick a skin before the match.
ALL_LOCKED_SECONDS = 10
DEFAULT_RANK_TEAM_SIZE = 5
POLICIES = ('legacy', 'elite_v1')
_IDENTIFIER = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_CODE = re.compile(r'^[0-9]{6}$')
_FIELDS = {
    'status': set(), 'subscribe': set(), 'online': set(),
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
    'rank_queue': set(), 'rank_cancel': set(),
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
                external_id=int(value.get('external_id', value.get('tank_ext', 0))))


def _merge_public(profile, old, update):
    update = dict(update)
    if 'avatar' in update and 'avatar_id' not in update:
        update['avatar_id'] = update['avatar']
    if 'tank_ext' in update and 'external_id' not in update:
        update['external_id'] = update['tank_ext']
    return _public(profile, {**old, **update})


def _rank_pairs(pending, season):
    # With a fixed gap cap and ordered divisions, crossing or nested pairs can
    # be replaced by adjacent pairs without losing a match or making it worse.
    size = pending[0]['team_size']
    ordered = [(sum(member['elo'] if member['season_id'] == season else ranked.INITIAL_RATING
                    for member in item['members']), item) for item in pending]
    ordered.sort(key=lambda row: (row[0], row[1]['queued'], row[1]['profile_id']))
    divisions = [ranked.section(total // size)['id'] for total, _ in ordered]
    count = len(ordered)
    scores = [(0, 0, 0, 0)] * (count + 1)
    take_pair = [False] * count
    for i in range(count - 2, -1, -1):
        scores[i] = scores[i + 1]
        elo, first = ordered[i]
        other_elo, second = ordered[i + 1]
        gap = other_elo - elo
        if gap > MAX_RANK_GAP * size:
            continue
        pairs, same_division, total_gap, wait_priority = scores[i + 2]
        score = (pairs + 1, same_division + (divisions[i] == divisions[i + 1]),
                 total_gap - gap, wait_priority - first['queued'] - second['queued'])
        if score >= scores[i]:
            scores[i] = score
            take_pair[i] = True
    i = 0
    while i < count:
        if take_pair[i]:
            yield sorted((ordered[i][1], ordered[i + 1][1]),
                         key=lambda item: (item['queued'], item['profile_id']))
            i += 2
        else:
            i += 1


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
        if self._rank_captain(profile) in self._queue:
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
            _need(camp in (None, 1), 'rank_party_camp', 'Hãy vào phe đồng đội trong phòng xếp hạng.')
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
                      level=1, tank_level=1, room_bot=True)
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
                    ranked=bool(ranked), rank_party=False, config=copied, seats=[None] * 10, locked=set(),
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
                        needs_resync=False, asset_protocol=0)
            self._peers[profile_id] = peer
            room = self._rooms.get(self._membership.get(profile_id))
            if room:
                seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
                seat.update(connected=True, disconnected_at=None, grace_reported=False)
                if room['phase'] in ('waiting', 'selecting'):
                    seat.update(public=deepcopy(peer['public']), private=deepcopy(peer['private']))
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
            self._cancel_rank(profile_id)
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
            self._cancel_rank(profile_id)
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
        if room['ranked']:
            self.close_room(room['room_id'], reason='rank_waiting_cancelled')
        else:
            self._leave(profile_id, room, reason)

    def detach(self, profile_id, generation=None, reason='left'):
        """Trusted adapter exit after the shared runtime's leave barrier.

        Ordinary JSON leave remains waiting-only. A deliberate exit during
        selection cancels that selection; ranked groups are dissolved before
        battle without pretending that a match was played. During battle the
        surviving actors keep their frozen runtime IDs until end_battle.
        """
        with self._guard:
            self._peer(profile_id, generation, connected=False)
            room = self._rooms.get(self._membership.get(profile_id))
            if room is None:
                return None
            room_id = room['room_id']
            if room['ranked'] and room['phase'] in ('waiting', 'selecting'):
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
            _need(action not in ('team', 'add_bot', 'remove_bot', 'bot_policy'), 'rank_party_humans',
                  'Phòng xếp hạng chỉ có người chơi cùng đội.')
            if action != 'ready':
                _need(room['owner_id'] not in self._queue and profile not in self._reserved,
                      'rank_party_queued', 'Hãy hủy tìm trận trước khi sửa đội hình.')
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
                if room['rank_party']:
                    _need(bot_setup.MAP_REGISTRY[mapped['mode_key']]['category'] not in ('entertainment', 'practice')
                          and not request.get('entertainment_mode'),
                          'invalid_map', 'Chọn bản đồ Đấu trường cho đội xếp hạng.')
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

    def open_rank_party(self, profile_id, generation, *, team_size=DEFAULT_RANK_TEAM_SIZE):
        config = bot_setup.room_map_config('pk_robo', multiplayer=True, team_size=team_size)
        return self.create(profile_id, generation, config, rank_party=True)

    def request_rank(self, profile_id, generation):
        with self._guard:
            if profile_id not in self._membership:
                self.open_rank_party(profile_id, generation)
            else:
                self.enqueue_rank(profile_id, generation)

    def _rank_captain(self, profile_id):
        room = self._rooms.get(self._membership.get(profile_id))
        return room['owner_id'] if room and room['rank_party'] else None

    def _rank_member(self, profile, now_season):
        peer = self._peer(profile)
        state = peer['private'].get('state', {})
        elo, season = state.get('elo'), state.get('season_id')
        if not _integer(elo, ranked.INITIAL_RATING, ranked.MAX_RATING):
            elo = ranked.INITIAL_RATING
        if not _integer(season, 1):
            season = now_season
        return dict(profile_id=profile, generation=peer['generation'], elo=elo, season_id=season)

    def enqueue_rank(self, profile_id, generation):
        with self._guard:
            self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            self._waiting(room)
            self._owner(profile_id, room)
            _need(room['rank_party'], 'rank_party_required', 'Hãy lập đội xếp hạng từ Đấu trường.')
            if profile_id in self._queue or profile_id in self._reserved:
                return
            size = self._team_size(room)
            seats = self._human_seats(room)
            _need(len(seats) == size and all(seat['camp'] == 1 and seat['connected'] for seat in seats),
                  'rank_team_incomplete', f'Đội cần đủ {size} người đang kết nối để tìm trận.')
            seats.sort(key=lambda seat: (seat['account_id'] != profile_id, seat['slot']))
            season = ranked.season_number(self._wall())
            members = [self._rank_member(seat['account_id'], season) for seat in seats]
            self._queue[profile_id] = dict(profile_id=profile_id, room_id=room['room_id'],
                                           team_size=size, mode=room['config']['mode'],
                                           queued=self._clock(), members=members)
            self._broadcast(room, 'queue_changed')
            self._presence()

    def _rank_team_valid(self, team):
        room = self._rooms.get(team['room_id'])
        if (not room or not room['rank_party'] or room['phase'] != 'waiting'
                or room['owner_id'] != team['profile_id'] or self._team_size(room) != team['team_size']
                or room['config']['mode'] != team['mode']):
            return False
        return all(self._membership.get(member['profile_id']) == team['room_id']
                   and (peer := self._peers.get(member['profile_id'])) is not None and peer['connected']
                   and peer['generation'] == member['generation'] for member in team['members'])

    def _return_rank_teams(self, reservation, *, cancelled=None):
        for team in reservation['teams']:
            for member in team['members']:
                self._reserved.pop(member['profile_id'], None)
                self._emit(member['profile_id'], 'queue_changed')
            if team['profile_id'] != cancelled and self._rank_team_valid(team):
                self._queue[team['profile_id']] = team

    def _cancel_rank(self, profile_id):
        captain = self._rank_captain(profile_id)
        queued = self._queue.pop(captain, None)
        reservation = self._reservations.pop(self._reserved.get(profile_id), None)
        changed = bool(queued or reservation)
        if queued:
            self._broadcast(self._rooms[queued['room_id']], 'queue_changed')
        if reservation:
            self._return_rank_teams(reservation, cancelled=captain)
        if changed:
            self._presence()
        return changed

    def cancel_rank(self, profile_id, generation):
        with self._guard:
            self._peer(profile_id, generation)
            captain = self._rank_captain(profile_id)
            _need(captain in (None, profile_id), 'owner_required', 'Chỉ chủ phòng được hủy tìm trận.')
            return self._cancel_rank(profile_id)

    def claim_rank_groups(self, profile_id=None, generation=None):
        """Reserve whole opposing teams together under the membership lock."""
        with self._guard:
            self._sweep()
            if profile_id is not None:
                self._peer(profile_id, generation)
                if profile_id not in self._queue:
                    return []
            if len(self._queue) < 2:
                return []
            pools = defaultdict(list)
            season = ranked.season_number(self._wall())
            for team in self._queue.values():
                pools[(team['team_size'], team['mode'])].append(team)
                season = max(season, *(member['season_id'] for member in team['members']))
            result = []
            for pending in pools.values():
                for teams in _rank_pairs(pending, season):
                    coordinator = teams[0]['profile_id']
                    if profile_id is not None and coordinator != profile_id:
                        continue
                    ident = 'rank-' + secrets.token_hex(12)
                    self._reservations[ident] = dict(teams=teams, created=self._clock(), season_id=season)
                    accounts = []
                    for team in teams:
                        self._queue.pop(team['profile_id'])
                        for member in team['members']:
                            account = member['profile_id']
                            accounts.append(account)
                            self._reserved[account] = ident
                            self._emit(account, 'queue_changed')
                    result.append(dict(reservation_id=ident, account_ids=accounts, coordinator_id=coordinator))
            if result:
                self._presence()
            return result

    def create_ranked(self, reservation_id):
        with self._guard:
            reservation = self._reservations.get(reservation_id)
            _need(reservation is not None, 'reservation_expired', 'Lượt ghép rank đã thay đổi.')
            teams = reservation['teams']
            _need(all(self._rank_team_valid(team) for team in teams), 'reservation_expired',
                  'Đội hình đã thay đổi trong lúc ghép rank.')
            first = teams[0]
            config = dict(self._rooms[first['room_id']]['config'], name='Đấu rank',
                          rank_season_id=reservation['season_id'])
            room = self._new_room(config, ranked=True)
            room['owner_id'] = first['profile_id']
            for base, team in zip((0, 5), teams):
                for slot, member in enumerate(team['members'], base):
                    peer = self._peer(member['profile_id'], member['generation'])
                    room['seats'][slot] = self._human(peer, slot)
            del self._reservations[reservation_id]
            for team in teams:
                for member in team['members']:
                    self._reserved.pop(member['profile_id'])
                self._delete_room(self._rooms[team['room_id']])
            self._rooms[room['room_id']] = room
            for seat in self._human_seats(room):
                self._membership[seat['account_id']] = room['room_id']
                self._emit(seat['account_id'], 'queue_changed')
            self._enter_selection(room, 60)
            return self._public_room(room)

    def release_rank_group(self, reservation_id):
        with self._guard:
            reservation = self._reservations.pop(reservation_id, None)
            if reservation is None:
                return False
            self._return_rank_teams(reservation)
            self._presence()
            return True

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
            _need(not room['rank_party'], 'rank_party_waiting', 'Hãy tìm trận để ghép với một đội xếp hạng khác.')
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

    def select(self, profile_id, generation, *, public=None, private=None, appearance=False):
        with self._guard:
            peer = self._peer(profile_id, generation)
            room = self._room_for(profile_id)
            locked = profile_id in room['locked']
            _need(room['phase'] == 'selecting' and not room['start_claim']
                  and (not locked or appearance) and self._clock() < room['selection_deadline'],
                  'selection_locked', 'Lượt chọn xe đã được khóa.')
            chosen_tank = (public or {}).get('tank_id') or (private or {}).get('state', {}).get('tank_id')
            if locked:
                # A locked player may only change the skin of the locked tank.
                _need(int(chosen_tank or 0) == int(peer['public'].get('tank_id') or 0),
                      'selection_locked', 'Đã chốt xe; chỉ có thể đổi skin.')
            _need(not is_retired_tank(chosen_tank), 'invalid_tank', 'Tank này đã ngừng hoạt động.')
            seat = next(s for s in self._human_seats(room) if s['account_id'] == profile_id)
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
                    cut = self._clock() + ALL_LOCKED_SECONDS
                    if room['selection_deadline'] > cut:
                        room['selection_deadline'] = cut
                    self._changed(room, 'selection_all_locked', profile_id)
                    self._broadcast(room, 'selection_all_locked')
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
        for captain, team in list(self._queue.items()):
            if not self._rank_team_valid(team):
                self._cancel_rank(captain)
        for ident, reservation in list(self._reservations.items()):
            if now - reservation['created'] > 30:
                self.release_rank_group(ident)
        for room in self._rooms.values():
            if room['phase'] not in ('selecting', 'battle'):
                continue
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
        queued = self._queue.get(self._rank_captain(profile))
        reserved = profile in self._reserved
        queue = dict(active=bool(queued or reserved), status='reserved' if reserved else 'waiting' if queued else 'idle',
                     wait_remaining_ms=0)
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
                    pass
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
                    self.request_rank(profile_id, generation)
                elif action == 'rank_cancel':
                    self.cancel_rank(profile_id, generation)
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
