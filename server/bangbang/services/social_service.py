"""M16 Online Social System: Friends, Friend Requests, Presence & Real-Time Chat (C60014/S60015)."""
from __future__ import annotations

from collections import deque
import contextlib
import json
import logging
import queue
import re
import struct
import threading
import time
from typing import Any

from bangbang.persistence import storage
from bangbang.services import guild_service as guilds
from bangbang.services import room_service

REQUEST = 60014
REPLY = 60015
VERSION = 1
MAX_REQUEST_BYTES = 2048
MAX_REPLY_BYTES = 60000
MAX_CHAT_LEN = 240
MAX_NOTE_LEN = 80
RATE_WINDOW_S = 5.0
RATE_LIMIT_COUNT = 6

CHANNELS = frozenset(('world', 'guild', 'room', 'whisper'))
ACTIONS = frozenset((
    'sync',
    'search_players',
    'send_friend_request',
    'respond_friend_request',
    'cancel_friend_request',
    'remove_friend',
    'block_player',
    'unblock_player',
    'send_chat',
    'history',
))

_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_CTRL = re.compile(r'[\x00-\x1f\x7f]+')
_LOG = logging.getLogger(__name__)


class SocialError(ValueError):
    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code = code
        self.details = details

    def envelope(self) -> dict[str, Any]:
        out: dict[str, Any] = {'code': self.code, 'message': str(self)}
        if self.details is not None:
            out['details'] = self.details
        return out


class SocialHub:
    """In-memory pub-sub + chat rate limiter scoped by process lifetime."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[int, list[queue.Queue]] = {}
        self._chat_times: dict[int, deque[float]] = {}

    def subscribe(self, profile_id: int) -> queue.Queue:
        pid = int(profile_id)
        inbox: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.setdefault(pid, []).append(inbox)
        return inbox

    def unsubscribe(self, profile_id: int, inbox: queue.Queue) -> None:
        pid = int(profile_id)
        with self._lock:
            items = self._subscribers.get(pid)
            if items and inbox in items:
                items.remove(inbox)
            if items is not None and not items:
                self._subscribers.pop(pid, None)

    def online_profile_ids(self) -> set[int]:
        with self._lock:
            return {pid for pid, queues in self._subscribers.items() if queues}

    def check_rate(self, profile_id: int, now_mono: float | None = None) -> bool:
        now = time.monotonic() if now_mono is None else float(now_mono)
        pid = int(profile_id)
        with self._lock:
            q = self._chat_times.setdefault(pid, deque())
            while q and now - q[0] >= RATE_WINDOW_S:
                q.popleft()
            if len(q) >= RATE_LIMIT_COUNT:
                return False
            q.append(now)
            return True

    def push(self, profile_ids, packet_or_payload: tuple[int, bytes] | dict[str, Any]) -> None:
        pkt = packet_or_payload if isinstance(packet_or_payload, tuple) else _reply_packet(packet_or_payload)
        with self._lock:
            targets: list[queue.Queue] = []
            for pid in set(int(p) for p in profile_ids):
                targets.extend(self._subscribers.get(pid, ()))
        for inbox in targets:
            try:
                inbox.put_nowait(pkt)
            except queue.Full:
                try:
                    inbox.get_nowait()
                    inbox.put_nowait(pkt)
                except Exception:
                    pass
            except Exception:
                pass

    def reset_for_tests(self) -> None:
        with self._lock:
            self._subscribers.clear()
            self._chat_times.clear()


HUB = SocialHub()


def subscribe(profile_id: int) -> queue.Queue:
    return HUB.subscribe(profile_id)


def unsubscribe(profile_id: int, inbox: queue.Queue) -> None:
    HUB.unsubscribe(profile_id, inbox)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _reply_packet(payload_dict: dict[str, Any]) -> tuple[int, bytes]:
    raw = _json(payload_dict).encode('utf-8')
    if len(raw) > MAX_REPLY_BYTES:
        raise SocialError('reply_too_large', 'Dữ liệu xã hội/chat vượt giới hạn truyền tải.')
    return REPLY, struct.pack('<H', len(raw)) + raw


def _now_ms(now: float | int | None = None) -> int:
    if now is not None:
        val = float(now)
        return int(val * 1000) if val < 10_000_000_000 else int(val)
    return time.time_ns() // 1_000_000


@contextlib.contextmanager
def _write_tx(db):
    own_tx = not db.in_transaction
    if own_tx:
        db.execute('BEGIN IMMEDIATE')
    try:
        yield db
        if own_tx:
            db.commit()
    except BaseException:
        if own_tx:
            db.rollback()
        raise


def _sanitize_text(raw: Any, max_len: int, *, allow_empty: bool = False) -> str:
    if not isinstance(raw, str):
        raise ValueError('Nội dung phải là chuỗi ký tự.')
    cleaned = _CTRL.sub(' ', raw)
    cleaned = ' '.join(cleaned.split()).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].strip()
    if not allow_empty and not cleaned:
        raise SocialError('empty_text', 'Nội dung không được để trống.')
    return cleaned


def ensure_schema(db) -> None:
    db.execute(
        'CREATE TABLE IF NOT EXISTS friends_v1 ('
        'profile_id INTEGER NOT NULL,'
        'friend_id INTEGER NOT NULL,'
        'created_ms INTEGER NOT NULL,'
        'PRIMARY KEY(profile_id, friend_id))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS friend_requests_v1 ('
        'id INTEGER PRIMARY KEY AUTOINCREMENT,'
        'from_profile INTEGER NOT NULL,'
        'to_profile INTEGER NOT NULL,'
        'note TEXT NOT NULL DEFAULT \'\','
        'status TEXT NOT NULL DEFAULT \'pending\','
        'created_ms INTEGER NOT NULL,'
        'updated_ms INTEGER NOT NULL,'
        'UNIQUE(from_profile, to_profile))'
    )
    db.execute(
        'CREATE INDEX IF NOT EXISTS idx_friend_requests_to '
        'ON friend_requests_v1(to_profile, status, updated_ms)'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS social_blocks_v1 ('
        'profile_id INTEGER NOT NULL,'
        'blocked_id INTEGER NOT NULL,'
        'created_ms INTEGER NOT NULL,'
        'PRIMARY KEY(profile_id, blocked_id))'
    )
    db.execute(
        'CREATE TABLE IF NOT EXISTS chat_messages_v1 ('
        'id INTEGER PRIMARY KEY AUTOINCREMENT,'
        'channel TEXT NOT NULL,'
        'target_id INTEGER NOT NULL DEFAULT 0,'
        'sender_id INTEGER NOT NULL,'
        'sender_name TEXT NOT NULL,'
        'sender_level INTEGER NOT NULL DEFAULT 1,'
        'sender_avatar INTEGER NOT NULL DEFAULT 0,'
        'sender_guild TEXT NOT NULL DEFAULT \'\','
        'body TEXT NOT NULL,'
        'created_ms INTEGER NOT NULL)'
    )
    db.execute(
        'CREATE INDEX IF NOT EXISTS idx_chat_channel_target '
        'ON chat_messages_v1(channel, target_id, id)'
    )


def initialize() -> None:
    with storage.connection(write=True) as db:
        ensure_schema(db)


def decode_request(body: bytes) -> dict[str, Any]:
    if len(body) < 2 or len(body) > MAX_REQUEST_BYTES:
        raise ValueError('Yêu cầu xã hội/chat vượt kích thước cho phép.')
    size, = struct.unpack_from('<H', body, 0)
    if 2 + size != len(body):
        raise ValueError('Khung dữ liệu xã hội/chat không khớp độ dài.')
    value = json.loads(body[2:].decode('utf-8'))
    if not isinstance(value, dict) or value.get('v') != VERSION:
        raise ValueError('Phiên bản giao thức xã hội/chat không hợp lệ.')
    req_id = value.get('request_id')
    if not isinstance(req_id, str) or not _ID.fullmatch(req_id):
        raise ValueError('Mã yêu cầu xã hội/chat không hợp lệ.')
    action = value.get('action')
    if action not in ACTIONS:
        raise ValueError('Thao tác xã hội/chat không hợp lệ.')
    if action == 'search_players':
        q = value.get('query', '')
        if not isinstance(q, str) or len(q) > 64:
            raise ValueError('Từ khóa tìm người chơi không hợp lệ.')
    elif action == 'send_friend_request':
        tid = value.get('target_id')
        if type(tid) is not int or tid <= 0:
            raise ValueError('Mã người chơi không hợp lệ.')
        note = value.get('note', '')
        if not isinstance(note, str) or len(note) > MAX_NOTE_LEN * 2:
            raise ValueError('Lời nhắn kết bạn không hợp lệ.')
    elif action == 'respond_friend_request':
        frid = value.get('friend_request_id')
        if type(frid) is not int or frid <= 0 or type(value.get('accept')) is not bool:
            raise ValueError('Thông tin phản hồi lời mời kết bạn không hợp lệ.')
    elif action == 'cancel_friend_request':
        frid = value.get('friend_request_id')
        if type(frid) is not int or frid <= 0:
            raise ValueError('Mã lời mời kết bạn không hợp lệ.')
    elif action == 'remove_friend':
        fid = value.get('friend_id')
        if type(fid) is not int or fid <= 0:
            raise ValueError('Mã bạn bè không hợp lệ.')
    elif action in ('block_player', 'unblock_player'):
        tid = value.get('target_id')
        if type(tid) is not int or tid <= 0:
            raise ValueError('Mã người chơi không hợp lệ.')
    elif action == 'send_chat':
        ch = value.get('channel')
        if ch not in CHANNELS:
            raise ValueError('Kênh chat không hợp lệ.')
        txt = value.get('text')
        if not isinstance(txt, str) or len(txt) > MAX_CHAT_LEN * 2:
            raise ValueError('Nội dung chat không hợp lệ.')
        tid = value.get('target_id', 0)
        if type(tid) is not int or tid < 0:
            raise ValueError('Đích kênh chat không hợp lệ.')
    elif action == 'history':
        ch = value.get('channel')
        if ch not in CHANNELS:
            raise ValueError('Kênh lịch sử chat không hợp lệ.')
        tid = value.get('target_id', 0)
        lim = value.get('limit', 50)
        if type(tid) is not int or tid < 0 or type(lim) is not int or not 1 <= lim <= 80:
            raise ValueError('Tham số lịch sử chat không hợp lệ.')
    return value


def _presence_snapshot(room_hub=None) -> dict[int, dict[str, Any]]:
    hub = room_service.HUB if room_hub is None else room_hub
    result: dict[int, dict[str, Any]] = {}
    if hub is not None and hasattr(hub, '_guard'):
        with hub._guard:
            for pid, peer in hub._peers.items():
                if not peer.get('connected'):
                    continue
                room = hub._rooms.get(hub._membership.get(pid))
                result[int(pid)] = {
                    'online': True,
                    'status': hub._status(peer),
                    'room_id': int(room['room_id']) if room else 0,
                    'room_code': str(room.get('code') or '') if room else '',
                    'can_invite': bool(hub._available(peer)),
                }
    for pid in HUB.online_profile_ids():
        if int(pid) not in result:
            result[int(pid)] = {
                'online': True,
                'status': 'lobby',
                'room_id': 0,
                'room_code': '',
                'can_invite': True,
            }
    return result


def _guild_membership_map(db, profile_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not profile_ids:
        return {}
    try:
        placeholders = ','.join('?' for _ in profile_ids)
        rows = db.execute(
            f'SELECT gm.profile, gm.guild, gm.team, g.name AS guild_name '
            f'FROM guild_members gm JOIN guilds g ON g.id = gm.guild '
            f'WHERE gm.profile IN ({placeholders})',
            tuple(profile_ids),
        ).fetchall()
    except Exception:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        out[int(row['profile'])] = {
            'guild_id': int(row['guild']),
            'team_id': int(row['team']),
            'guild_name': str(row['guild_name'] or ''),
        }
    return out


def _player_profiles(db, profile_ids: list[int], presence: dict[int, dict[str, Any]]) -> dict[int, dict[str, Any]]:
    ids = sorted({int(pid) for pid in profile_ids if int(pid) > 0})
    if not ids:
        return {}
    placeholders = ','.join('?' for _ in ids)
    world_rows = db.execute(
        f'SELECT profile_id, state FROM worlds WHERE profile_id IN ({placeholders})',
        tuple(ids),
    ).fetchall()
    guild_map = _guild_membership_map(db, ids)
    out: dict[int, dict[str, Any]] = {}
    for row in world_rows:
        pid = int(row['profile_id'])
        try:
            st = json.loads(row['state'])
        except Exception:
            continue
        p = presence.get(pid, {})
        gm = guild_map.get(pid, {})
        out[pid] = {
            'profile_id': pid,
            'char_uuid': str(st.get('char_uuid') or ''),
            'name': str(st.get('name') or f'Player {pid}'),
            'level': int(st.get('level') or 1),
            'avatar_id': int(st.get('avatar') or 0),
            'guild_id': gm.get('guild_id', 0),
            'guild_name': gm.get('guild_name', ''),
            'online': bool(p.get('online', False)),
            'status': str(p.get('status') or ('lobby' if p.get('online') else 'offline')),
            'room_id': int(p.get('room_id') or 0),
            'room_code': str(p.get('room_code') or ''),
            'can_invite': bool(p.get('can_invite', False)),
        }
    return out


def _sender_guild_id(db, profile_id: int) -> tuple[int, str]:
    gm = _guild_membership_map(db, [profile_id]).get(int(profile_id))
    if not gm:
        return 0, ''
    return int(gm['guild_id']), str(gm['guild_name'])


def _online_guild_members(db, guild_id: int) -> list[int]:
    if guild_id <= 0:
        return []
    try:
        rows = db.execute('SELECT profile FROM guild_members WHERE guild=?', (guild_id,)).fetchall()
        return [int(r[0]) for r in rows]
    except Exception:
        return []


def _room_context(profile_id: int, session_state: dict[str, Any], room_hub=None) -> tuple[int, list[int]]:
    hub = room_service.HUB if room_hub is None else room_hub
    if hub is not None:
        try:
            rdata = hub.room_for(int(profile_id))
        except Exception:
            rdata = None
        if rdata and rdata.get('room_id'):
            recipients = [int(m['account_id']) for m in rdata.get('members', []) if m.get('account_id')]
            return int(rdata['room_id']), recipients or [int(profile_id)]
    room = (session_state or {}).get('room')
    if isinstance(room, dict) and room.get('room_id'):
        return int(room['room_id']), [int(profile_id)]
    return 0, []


def _format_chat_row(row) -> dict[str, Any]:
    return {
        'id': int(row['id']),
        'channel': str(row['channel']),
        'target_id': int(row['target_id']),
        'sender_id': int(row['sender_id']),
        'sender_name': str(row['sender_name']),
        'sender_level': int(row['sender_level']),
        'sender_avatar': int(row['sender_avatar']),
        'sender_guild': str(row['sender_guild'] or ''),
        'text': str(row['body']),
        'created_ms': int(row['created_ms']),
    }


def _blocked_sets(db, pid: int) -> tuple[set[int], set[int]]:
    mine = {int(r[0]) for r in db.execute('SELECT blocked_id FROM social_blocks_v1 WHERE profile_id=?', (pid,))}
    by_others = {int(r[0]) for r in db.execute('SELECT profile_id FROM social_blocks_v1 WHERE blocked_id=?', (pid,))}
    return mine, by_others


def _query_channel_history(
    db,
    pid: int,
    channel: str,
    target_id: int = 0,
    *,
    limit: int = 40,
    blocked_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    blocked = blocked_ids if blocked_ids is not None else _blocked_sets(db, pid)[0]
    lim = max(1, min(80, int(limit)))
    if channel == 'world':
        rows = db.execute(
            'SELECT * FROM chat_messages_v1 WHERE channel=\'world\' ORDER BY id DESC LIMIT ?',
            (lim + 15,),
        ).fetchall()
        msgs = [_format_chat_row(r) for r in reversed(rows) if int(r['sender_id']) not in blocked]
        return msgs[-lim:]
    if channel == 'guild':
        if target_id <= 0:
            return []
        rows = db.execute(
            'SELECT * FROM chat_messages_v1 WHERE channel=\'guild\' AND target_id=? ORDER BY id DESC LIMIT ?',
            (int(target_id), lim),
        ).fetchall()
        return [_format_chat_row(r) for r in reversed(rows) if int(r['sender_id']) not in blocked]
    if channel == 'room':
        if target_id <= 0:
            return []
        rows = db.execute(
            'SELECT * FROM chat_messages_v1 WHERE channel=\'room\' AND target_id=? ORDER BY id DESC LIMIT ?',
            (int(target_id), lim),
        ).fetchall()
        return [_format_chat_row(r) for r in reversed(rows)]
    if channel == 'whisper':
        if target_id > 0:
            rows = db.execute(
                'SELECT * FROM chat_messages_v1 WHERE channel=\'whisper\' AND '
                '((sender_id=? AND target_id=?) OR (sender_id=? AND target_id=?)) '
                'ORDER BY id DESC LIMIT ?',
                (pid, int(target_id), int(target_id), pid, lim),
            ).fetchall()
        else:
            rows = db.execute(
                'SELECT * FROM chat_messages_v1 WHERE channel=\'whisper\' AND '
                '(sender_id=? OR target_id=?) ORDER BY id DESC LIMIT ?',
                (pid, pid, lim),
            ).fetchall()
        return [_format_chat_row(r) for r in reversed(rows)]
    return []


def build_sync_snapshot(db, pid: int, session_state: dict[str, Any], *, room_hub=None) -> dict[str, Any]:
    ensure_schema(db)
    presence = _presence_snapshot(room_hub)
    friend_rows = db.execute(
        'SELECT friend_id, created_ms FROM friends_v1 WHERE profile_id=? ORDER BY created_ms DESC',
        (pid,),
    ).fetchall()
    in_reqs = db.execute(
        'SELECT id, from_profile, to_profile, note, created_ms FROM friend_requests_v1 '
        'WHERE to_profile=? AND status=\'pending\' ORDER BY updated_ms DESC',
        (pid,),
    ).fetchall()
    out_reqs = db.execute(
        'SELECT id, from_profile, to_profile, note, created_ms FROM friend_requests_v1 '
        'WHERE from_profile=? AND status=\'pending\' ORDER BY updated_ms DESC',
        (pid,),
    ).fetchall()
    blocked_mine, _ = _blocked_sets(db, pid)
    guild_id, guild_name = _sender_guild_id(db, pid)
    guild_member_ids = _online_guild_members(db, guild_id) if guild_id else []
    room_id, _ = _room_context(pid, session_state, room_hub)

    all_ids = (
        [int(r['friend_id']) for r in friend_rows]
        + [int(r['from_profile']) for r in in_reqs]
        + [int(r['to_profile']) for r in out_reqs]
        + list(blocked_mine)
        + list(presence.keys())
        + guild_member_ids
    )
    profiles = _player_profiles(db, all_ids, presence)

    friends = []
    for r in friend_rows:
        fid = int(r['friend_id'])
        prof = profiles.get(fid)
        if prof:
            friends.append({**prof, 'since_ms': int(r['created_ms'])})
    friends.sort(key=lambda item: (not item['online'], item['name'].lower(), item['profile_id']))

    incoming = []
    for r in in_reqs:
        fid = int(r['from_profile'])
        prof = profiles.get(fid)
        if prof:
            incoming.append({
                'friend_request_id': int(r['id']),
                'note': str(r['note'] or ''),
                'created_ms': int(r['created_ms']),
                'player': prof,
            })

    outgoing = []
    for r in out_reqs:
        tid = int(r['to_profile'])
        prof = profiles.get(tid)
        if prof:
            outgoing.append({
                'friend_request_id': int(r['id']),
                'note': str(r['note'] or ''),
                'created_ms': int(r['created_ms']),
                'player': prof,
            })

    blocked = [profiles[bid] for bid in sorted(blocked_mine) if bid in profiles]
    online_players = sorted(
        [prof for oid, prof in profiles.items() if oid in presence and oid not in blocked_mine],
        key=lambda item: (item['profile_id'] != pid, item['name'].lower(), item['profile_id']),
    )
    guild_members = sorted(
        [profiles[mid] for mid in guild_member_ids if mid in profiles],
        key=lambda item: (not item['online'], item['name'].lower(), item['profile_id']),
    )

    recent_whispers = _query_channel_history(db, pid, 'whisper', 0, limit=60, blocked_ids=blocked_mine)
    whisper_peer_ids = sorted({
        int(m['target_id']) if int(m['sender_id']) == pid else int(m['sender_id'])
        for m in recent_whispers
    })
    extra_peers = [wp for wp in whisper_peer_ids if wp not in profiles]
    if extra_peers:
        profiles.update(_player_profiles(db, extra_peers, presence))
    whisper_peers = [profiles[wp] for wp in whisper_peer_ids if wp in profiles]

    return {
        'self_id': pid,
        'friends': friends,
        'incoming_requests': incoming,
        'outgoing_requests': outgoing,
        'blocked': blocked,
        'online_players': online_players,
        'online_ids': sorted(presence.keys()),
        'guild': {
            'guild_id': guild_id,
            'guild_name': guild_name,
            'members': guild_members,
        } if guild_id else None,
        'room_id': room_id,
        'recent': {
            'world': _query_channel_history(db, pid, 'world', 0, limit=40, blocked_ids=blocked_mine),
            'guild': _query_channel_history(db, pid, 'guild', guild_id, limit=40, blocked_ids=blocked_mine),
            'room': _query_channel_history(db, pid, 'room', room_id, limit=40, blocked_ids=blocked_mine),
            'whisper': recent_whispers,
        },
        'whisper_peers': whisper_peers,
    }


def _relation_for(
    pid: int,
    target_id: int,
    friend_ids: set[int],
    pending_out: set[int],
    pending_in: set[int],
    blocked: set[int],
) -> str:
    if target_id == pid:
        return 'self'
    if target_id in blocked:
        return 'blocked'
    if target_id in friend_ids:
        return 'friend'
    if target_id in pending_out:
        return 'pending_out'
    if target_id in pending_in:
        return 'pending_in'
    return 'none'


def _search_players(db, pid: int, query: str, *, room_hub=None) -> list[dict[str, Any]]:
    presence = _presence_snapshot(room_hub)
    q = _sanitize_text(query, 40, allow_empty=True).lower()
    friend_ids = {int(r[0]) for r in db.execute('SELECT friend_id FROM friends_v1 WHERE profile_id=?', (pid,))}
    pending_out = {
        int(r[0])
        for r in db.execute(
            'SELECT to_profile FROM friend_requests_v1 WHERE from_profile=? AND status=\'pending\'', (pid,)
        )
    }
    pending_in = {
        int(r[0])
        for r in db.execute(
            'SELECT from_profile FROM friend_requests_v1 WHERE to_profile=? AND status=\'pending\'', (pid,)
        )
    }
    blocked, _ = _blocked_sets(db, pid)

    matched_ids: list[int] = []
    if not q:
        matched_ids.extend(sorted(oid for oid in presence.keys() if oid != pid))
    for row in db.execute('SELECT profile_id, state FROM worlds ORDER BY updated_ms DESC LIMIT 200'):
        cid = int(row['profile_id'])
        if cid == pid:
            continue
        if not q:
            if cid not in matched_ids:
                matched_ids.append(cid)
            if len(matched_ids) >= 25:
                break
            continue
        try:
            st = json.loads(row['state'])
        except Exception:
            continue
        name = str(st.get('name') or '').lower()
        cuuid = str(st.get('char_uuid') or '').lower()
        if q in name or q == str(cid) or q in cuuid:
            matched_ids.append(cid)
            if len(matched_ids) >= 25:
                break

    profiles = _player_profiles(db, matched_ids[:25], presence)
    results = []
    for cid in matched_ids[:25]:
        prof = profiles.get(cid)
        if not prof:
            continue
        results.append({
            **prof,
            'relation': _relation_for(pid, cid, friend_ids, pending_out, pending_in, blocked),
        })
    results.sort(key=lambda r: (not r['online'], r['name'].lower(), r['profile_id']))
    return results


def _push_social_event(targets: list[int], event_name: str, extra: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {
        'v': VERSION,
        'ok': True,
        'action': 'event',
        'request_id': '',
        'event': event_name,
    }
    if extra:
        payload.update(extra)
    try:
        HUB.push(targets, _reply_packet(payload))
    except Exception as exc:
        _LOG.debug('[social] Failed to push event %s: %s', event_name, exc)


def handle_request(
    db,
    state: dict[str, Any],
    body: bytes,
    *,
    room_hub=None,
    now: float | int | None = None,
) -> tuple[list[tuple[int, bytes]], list[tuple[int, bytes]]]:
    """Handle C60014 social/chat request on GATE connection."""
    req_id = ''
    action = 'sync'
    try:
        req = decode_request(body)
        req_id = req['request_id']
        action = req['action']
        pid = int(state.get('char_id') or storage.profile_id())
        now_ms = _now_ms(now)
        ensure_schema(db)

        if action == 'sync':
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            return [_reply_packet({'v': VERSION, 'ok': True, 'action': 'sync', 'request_id': req_id, 'snapshot': snap})], []

        if action == 'search_players':
            rows = _search_players(db, pid, req.get('query', ''), room_hub=room_hub)
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': 'search_players', 'request_id': req_id,
                'query': req.get('query', ''), 'players': rows,
            })], []

        if action == 'send_friend_request':
            target_id = int(req['target_id'])
            if target_id == pid:
                raise SocialError('self_target', 'Không thể kết bạn với chính mình.')
            target_row = db.execute('SELECT 1 FROM worlds WHERE profile_id=?', (target_id,)).fetchone()
            if not target_row:
                raise SocialError('player_not_found', 'Không tìm thấy người chơi này.')
            blocked_mine, blocked_by = _blocked_sets(db, pid)
            if target_id in blocked_mine or target_id in blocked_by:
                raise SocialError('blocked', 'Không thể gửi lời mời kết bạn do danh sách chặn.')
            already = db.execute(
                'SELECT 1 FROM friends_v1 WHERE profile_id=? AND friend_id=?', (pid, target_id)
            ).fetchone()
            if already:
                raise SocialError('already_friends', 'Hai bạn đã là bạn bè.')
            note = _sanitize_text(req.get('note', ''), MAX_NOTE_LEN, allow_empty=True)
            reverse = db.execute(
                'SELECT id FROM friend_requests_v1 WHERE from_profile=? AND to_profile=? AND status=\'pending\'',
                (target_id, pid),
            ).fetchone()
            if reverse:
                with _write_tx(db):
                    db.execute(
                        'INSERT OR IGNORE INTO friends_v1(profile_id,friend_id,created_ms) VALUES(?,?,?)',
                        (pid, target_id, now_ms),
                    )
                    db.execute(
                        'INSERT OR IGNORE INTO friends_v1(profile_id,friend_id,created_ms) VALUES(?,?,?)',
                        (target_id, pid, now_ms),
                    )
                    db.execute(
                        'UPDATE friend_requests_v1 SET status=\'accepted\', updated_ms=? WHERE id=?',
                        (now_ms, int(reverse[0])),
                    )
                    db.execute(
                        'DELETE FROM friend_requests_v1 WHERE from_profile=? AND to_profile=?',
                        (pid, target_id),
                    )
                snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
                _push_social_event([target_id], 'friend_updated', {'by_id': pid, 'kind': 'accepted'})
                return [_reply_packet({
                    'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id,
                    'auto_accepted': True, 'snapshot': snap,
                })], []

            with _write_tx(db):
                db.execute(
                    'INSERT INTO friend_requests_v1(from_profile,to_profile,note,status,created_ms,updated_ms) '
                    'VALUES(?,?,?,?,?,?) '
                    'ON CONFLICT(from_profile,to_profile) DO UPDATE SET note=excluded.note, status=\'pending\', updated_ms=excluded.updated_ms',
                    (pid, target_id, note, 'pending', now_ms, now_ms),
                )
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            _push_social_event([target_id], 'friend_request', {'from_id': pid})
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id,
                'auto_accepted': False, 'snapshot': snap,
            })], []

        if action == 'respond_friend_request':
            frid = int(req['friend_request_id'])
            accept = bool(req['accept'])
            row = db.execute(
                'SELECT id, from_profile, to_profile, status FROM friend_requests_v1 WHERE id=?', (frid,)
            ).fetchone()
            if not row or int(row['to_profile']) != pid or row['status'] != 'pending':
                raise SocialError('request_not_found', 'Lời mời kết bạn không còn hiệu lực.')
            from_id = int(row['from_profile'])
            with _write_tx(db):
                if accept:
                    db.execute(
                        'INSERT OR IGNORE INTO friends_v1(profile_id,friend_id,created_ms) VALUES(?,?,?)',
                        (pid, from_id, now_ms),
                    )
                    db.execute(
                        'INSERT OR IGNORE INTO friends_v1(profile_id,friend_id,created_ms) VALUES(?,?,?)',
                        (from_id, pid, now_ms),
                    )
                    db.execute(
                        'UPDATE friend_requests_v1 SET status=\'accepted\', updated_ms=? WHERE id=?',
                        (now_ms, frid),
                    )
                else:
                    db.execute(
                        'UPDATE friend_requests_v1 SET status=\'declined\', updated_ms=? WHERE id=?',
                        (now_ms, frid),
                    )
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            _push_social_event([from_id], 'friend_updated', {'by_id': pid, 'kind': 'accepted' if accept else 'declined'})
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id,
                'accepted': accept, 'snapshot': snap,
            })], []

        if action == 'cancel_friend_request':
            frid = int(req['friend_request_id'])
            row = db.execute(
                'SELECT id, from_profile, to_profile, status FROM friend_requests_v1 WHERE id=?', (frid,)
            ).fetchone()
            if not row or int(row['from_profile']) != pid or row['status'] != 'pending':
                raise SocialError('request_not_found', 'Không tìm thấy lời mời đang chờ để hủy.')
            target_id = int(row['to_profile'])
            with _write_tx(db):
                db.execute('DELETE FROM friend_requests_v1 WHERE id=?', (frid,))
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            _push_social_event([target_id], 'friend_updated', {'by_id': pid, 'kind': 'canceled'})
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id, 'snapshot': snap,
            })], []

        if action == 'remove_friend':
            fid = int(req['friend_id'])
            with _write_tx(db):
                cur = db.execute(
                    'DELETE FROM friends_v1 WHERE (profile_id=? AND friend_id=?) OR (profile_id=? AND friend_id=?)',
                    (pid, fid, fid, pid),
                )
            if cur.rowcount == 0:
                raise SocialError('not_friends', 'Người chơi này hiện không nằm trong danh sách bạn bè.')
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            _push_social_event([fid], 'friend_updated', {'by_id': pid, 'kind': 'removed'})
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id, 'snapshot': snap,
            })], []

        if action == 'block_player':
            tid = int(req['target_id'])
            if tid == pid:
                raise SocialError('self_target', 'Không thể tự chặn chính mình.')
            if not db.execute('SELECT 1 FROM worlds WHERE profile_id=?', (tid,)).fetchone():
                raise SocialError('player_not_found', 'Không tìm thấy người chơi này.')
            with _write_tx(db):
                db.execute(
                    'INSERT OR IGNORE INTO social_blocks_v1(profile_id,blocked_id,created_ms) VALUES(?,?,?)',
                    (pid, tid, now_ms),
                )
                db.execute(
                    'DELETE FROM friends_v1 WHERE (profile_id=? AND friend_id=?) OR (profile_id=? AND friend_id=?)',
                    (pid, tid, tid, pid),
                )
                db.execute(
                    'DELETE FROM friend_requests_v1 WHERE (from_profile=? AND to_profile=?) OR (from_profile=? AND to_profile=?)',
                    (pid, tid, tid, pid),
                )
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            _push_social_event([tid], 'friend_updated', {'by_id': pid, 'kind': 'removed'})
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id, 'snapshot': snap,
            })], []

        if action == 'unblock_player':
            tid = int(req['target_id'])
            with _write_tx(db):
                db.execute('DELETE FROM social_blocks_v1 WHERE profile_id=? AND blocked_id=?', (pid, tid))
            snap = build_sync_snapshot(db, pid, state, room_hub=room_hub)
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': action, 'request_id': req_id, 'snapshot': snap,
            })], []

        if action == 'send_chat':
            channel = str(req['channel'])
            clean_text = _sanitize_text(req['text'], MAX_CHAT_LEN)
            if not HUB.check_rate(pid):
                raise SocialError('rate_limited', 'Bạn nhắn quá nhanh. Vui lòng chờ vài giây rồi thử lại.')

            guild_id, guild_name = _sender_guild_id(db, pid)
            target_id = 0
            recipients: list[int] = []
            if channel == 'world':
                target_id = 0
                blockers = {
                    int(r[0]) for r in db.execute('SELECT profile_id FROM social_blocks_v1 WHERE blocked_id=?', (pid,))
                }
                recipients = [oid for oid in HUB.online_profile_ids() if oid not in blockers]
                if pid not in recipients:
                    recipients.append(pid)
            elif channel == 'guild':
                if guild_id <= 0:
                    raise SocialError('not_in_guild', 'Bạn chưa gia nhập Guild nào.')
                target_id = guild_id
                recipients = _online_guild_members(db, guild_id)
                if pid not in recipients:
                    recipients.append(pid)
            elif channel == 'room':
                room_id, room_members = _room_context(pid, state, room_hub)
                if room_id <= 0:
                    raise SocialError('not_in_room', 'Bạn cần ở trong phòng chơi để dùng kênh Phòng.')
                target_id = room_id
                recipients = room_members
            elif channel == 'whisper':
                target_id = int(req.get('target_id') or 0)
                if target_id <= 0 or target_id == pid:
                    raise SocialError('invalid_whisper_target', 'Chọn người chơi hợp lệ để nhắn riêng.')
                if not db.execute('SELECT 1 FROM worlds WHERE profile_id=?', (target_id,)).fetchone():
                    raise SocialError('player_not_found', 'Người nhận tin nhắn không tồn tại.')
                blocked_mine, blocked_by = _blocked_sets(db, pid)
                if target_id in blocked_mine or target_id in blocked_by:
                    raise SocialError('blocked', 'Không thể nhắn tin do danh sách chặn.')
                recipients = [pid, target_id]

            sender_name = str(state.get('name') or f'Player {pid}')
            sender_level = int(state.get('level') or 1)
            sender_avatar = int(state.get('avatar') or 0)

            with _write_tx(db):
                cur = db.execute(
                    'INSERT INTO chat_messages_v1('
                    'channel,target_id,sender_id,sender_name,sender_level,sender_avatar,sender_guild,body,created_ms'
                    ') VALUES(?,?,?,?,?,?,?,?,?) RETURNING id',
                    (channel, target_id, pid, sender_name, sender_level, sender_avatar, guild_name, clean_text, now_ms),
                )
                msg_id = int(cur.fetchone()[0])

            msg_obj = {
                'id': msg_id,
                'channel': channel,
                'target_id': target_id,
                'sender_id': pid,
                'sender_name': sender_name,
                'sender_level': sender_level,
                'sender_avatar': sender_avatar,
                'sender_guild': guild_name,
                'text': clean_text,
                'created_ms': now_ms,
            }
            peer_recipients = [r for r in recipients if r != pid]
            if peer_recipients:
                _push_social_event(peer_recipients, 'chat_message', {'message': msg_obj})
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': 'send_chat', 'request_id': req_id, 'message': msg_obj,
            })], []

        if action == 'history':
            channel = str(req['channel'])
            limit = int(req.get('limit', 50))
            blocked_mine, _ = _blocked_sets(db, pid)
            target_id = int(req.get('target_id') or 0)
            if channel == 'guild':
                guild_id, _ = _sender_guild_id(db, pid)
                if guild_id <= 0:
                    return [_reply_packet({
                        'v': VERSION, 'ok': True, 'action': 'history', 'request_id': req_id,
                        'channel': channel, 'target_id': 0, 'messages': [],
                    })], []
                target_id = guild_id
            elif channel == 'room':
                room_id, _ = _room_context(pid, state, room_hub)
                target_id = room_id
            msgs = _query_channel_history(db, pid, channel, target_id, limit=limit, blocked_ids=blocked_mine)
            return [_reply_packet({
                'v': VERSION, 'ok': True, 'action': 'history', 'request_id': req_id,
                'channel': channel, 'target_id': target_id, 'messages': msgs,
            })], []

        raise SocialError('unsupported_action', 'Thao tác xã hội/chat chưa được hỗ trợ.')
    except SocialError as exc:
        return [_reply_packet({'v': VERSION, 'ok': False, 'action': action, 'request_id': req_id, 'error': exc.envelope()})], []
    except (ValueError, UnicodeError, json.JSONDecodeError, struct.error) as exc:
        return [_reply_packet({
            'v': VERSION, 'ok': False, 'action': action, 'request_id': req_id,
            'error': {'code': 'invalid_request', 'message': str(exc)},
        })], []
