#!/usr/bin/env python3
"""B5 active-combat load harness (real HTTP/WebSocket transport).

Runs outside the game server container. Each virtual player performs the real
browser flow: HTTP /api/login session -> AUTH native login -> GATE lobby sync ->
rooms-v1 create/join/ready/selection -> asset readiness ack -> battle entry ->
native combat inputs. It records client latency/disconnect evidence and scrapes
the server's bounded /b5/metrics endpoint.

No game rules are implemented here; every frame is validated by the server.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import random
import socket
import struct
import sys
import threading
import time
import urllib.request
from collections import deque

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def pstr(text: str) -> bytes:
    raw = text.encode('utf-8')
    return struct.pack('<H', len(raw)) + raw


def frame(mid: int, body: bytes = b'') -> bytes:
    inner = struct.pack('<H', mid) + struct.pack('<I', 0) + body
    return struct.pack('<H', 2 + len(inner)) + inner


def percentile(values, q):
    if not values:
        return 0.0
    ordered = sorted(values)
    i = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[i]


def client_build(host, port):
    with urllib.request.urlopen(f'http://{host}:{port}/api/auth_config?build=tool', timeout=10) as response:
        return json.load(response)['clientBuild']


class WS:
    def __init__(self, host, port, role, cookie):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = bytearray()
        key = base64.b64encode(os.urandom(16)).decode('ascii')
        origin = f'http://{host}:{port}'
        request = (
            f'GET /html5/ws?role={role}&build={client_build(host, port)} HTTP/1.1\r\n'
            f'Host: {host}:{port}\r\n'
            f'Origin: {origin}\r\n'
            f'Upgrade: websocket\r\n'
            f'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            f'Sec-WebSocket-Version: 13\r\n'
            f'Cookie: {cookie}\r\n\r\n'
        ).encode('ascii')
        self.sock.sendall(request)
        header = b''
        while b'\r\n\r\n' not in header:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError('websocket handshake closed')
            header += chunk
            if len(header) > 65536:
                raise ConnectionError('websocket handshake too large')
        head, rest = header.split(b'\r\n\r\n', 1)
        if b' 101 ' not in head.split(b'\r\n', 1)[0]:
            raise ConnectionError('websocket upgrade failed: ' + head[:200].decode('latin1'))
        self.buf.extend(rest)

    def send(self, payload: bytes, opcode: int = 2):
        n = len(payload)
        if n < 126:
            header = bytes((0x80 | opcode, 0x80 | n))
        elif n <= 65535:
            header = bytes((0x80 | opcode, 0x80 | 126)) + struct.pack('!H', n)
        else:
            header = bytes((0x80 | opcode, 0x80 | 127)) + struct.pack('!Q', n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def recv(self, timeout: float):
        self.sock.settimeout(timeout)
        try:
            data = self.sock.recv(65536)
        except socket.timeout:
            return []
        if not data:
            raise EOFError('websocket closed')
        self.buf.extend(data)
        out = []
        while True:
            if len(self.buf) < 2:
                break
            first, second = self.buf[0], self.buf[1]
            n = second & 0x7F
            offset = 2
            if n == 126:
                if len(self.buf) < 4:
                    break
                n = struct.unpack_from('!H', self.buf, 2)[0]
                offset = 4
            elif n == 127:
                if len(self.buf) < 10:
                    break
                n = struct.unpack_from('!Q', self.buf, 2)[0]
                offset = 10
            if len(self.buf) < offset + n:
                break
            payload = bytes(self.buf[offset:offset + n])
            del self.buf[:offset + n]
            opcode = first & 0x0F
            if opcode == 8:
                raise EOFError('websocket close frame')
            if opcode in (1, 2):
                out.append(payload)
        return out

    def close(self):
        try:
            self.send(struct.pack('!H', 1000), 8)
        except Exception:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def http_login(host, port, username, password):
    body = json.dumps({'username': username, 'password': password}).encode()
    conn = http.client.HTTPConnection(host, port, timeout=15)
    try:
        conn.request('POST', '/api/login', body=body,
                     headers={'Content-Type': 'application/json', 'Host': f'{host}:{port}'})
        resp = conn.getresponse()
        payload = json.loads(resp.read() or b'{}')
        cookie_header = resp.getheader('Set-Cookie') or ''
        return resp.status, payload, cookie_header
    finally:
        conn.close()


class Player:
    def __init__(self, index, cred, host, port, rng):
        self.index = index
        self.cred = cred
        self.host = host
        self.port = port
        self.rng = rng
        self.username = cred['username']
        self.profile = int(cred['profile_id'])
        self.char_uuid = cred['char_uuid']
        self.cookie = cred['cookie']
        self.login_token = cred['login_token']
        self.ws = None
        self.reader = None
        self.stop = threading.Event()
        self.inbox = deque()
        self.cv = threading.Condition()
        self.pending = {}
        self.replies = {}
        self.latest = {}
        self.started = False
        self.scene_id = 0
        self.map_id = 0
        self.x = 0
        self.y = 0
        self.pos_known = False
        self.room_code = 0
        self.room_id = 0
        self.object_id = 0
        self.camp = 1
        self.phase = 'init'
        self.error = ''
        self.connected = False
        self.read_pause_until = 0.0
        self.peak_gap = 0.0
        self.last_rx = time.monotonic()
        self.rx_messages = 0
        self.rx_bytes = 0
        self.latencies = []
        self.latency_reported = 0
        self._seq = 0
        self._mail_buf = bytearray()
        self.input_sent = 0
        self.login_key = 0
        self.last_tip = None

    # ---------------- transport ----------------
    def connect_gate(self):
        ws = WS(self.host, self.port, 'GATE', self.cookie)
        self.ws = ws
        ws.send(frame(52, struct.pack('<III', 1, 0, 0) + pstr('1.0')))
        ws.send(frame(54, struct.pack('<II', self.login_key, self.profile)))
        ws.send(frame(56, pstr(self.char_uuid) + pstr('') + struct.pack('<I', self.profile)
                           + pstr('') + struct.pack('<h', 0)))
        ws.send(frame(72))
        ws.send(frame(165))
        self.reader = threading.Thread(target=self._read_loop, args=(ws,),
                                       name=f'b5-{self.index}', daemon=True)
        self.reader.start()
        self.connected = True

    def auth_and_gate(self):
        auth = WS(self.host, self.port, 'AUTH', self.cookie)
        try:
            auth.send(frame(52, struct.pack('<III', 1, 0, 0) + pstr('curVersion=1')))
            auth.send(frame(51, b'\x01' + b''.join(pstr(v) for v in (
                self.username, self.login_token, '', '', '', '', '', '')) + struct.pack('<I', 0)))
            key = None
            deadline = time.monotonic() + 10
            buf = bytearray()
            seen = []
            while time.monotonic() < deadline and key is None:
                payloads = auth.recv(0.5)
                for payload in payloads:
                    buf.extend(payload)
                    while len(buf) >= 4:
                        length = struct.unpack_from('<H', buf, 0)[0]
                        if length < 4:
                            # Native relay prefixes the stream with 00 00.
                            if buf[:2] == b'\x00\x00':
                                del buf[:2]
                            else:
                                del buf[0]
                            continue
                        if len(buf) < length:
                            break
                        msg = bytes(buf[:length])
                        del buf[:length]
                        if len(msg) >= 8:
                            mid = struct.unpack_from('<H', msg, 2)[0]
                            seen.append(mid)
                            if mid == 0x0385:
                                key, _exp, _one, ident = struct.unpack_from('<4I', msg, 8)
                                if int(ident) != self.profile:
                                    raise ConnectionError('AUTH profile mismatch')
            if not key:
                raise TimeoutError(f'AUTH login timeout mids={seen[-12:]}')
            self.login_key = key
        finally:
            auth.close()
        self.connect_gate()

    def _read_loop(self, ws):
        try:
            while not self.stop.is_set() and self.ws is ws:
                now = time.monotonic()
                if now < self.read_pause_until:
                    time.sleep(min(0.2, self.read_pause_until - now))
                    continue
                payloads = ws.recv(0.5)
                if not payloads:
                    gap = time.monotonic() - self.last_rx
                    if gap > self.peak_gap:
                        self.peak_gap = gap
                    continue
                self.last_rx = time.monotonic()
                for payload in payloads:
                    self.rx_bytes += len(payload)
                    self._mail_buf.extend(payload)
                    while len(self._mail_buf) >= 4:
                        length = struct.unpack_from('<H', self._mail_buf, 0)[0]
                        if length < 4 or length > 1_000_000:
                            if self._mail_buf[:2] == b'\x00\x00':
                                del self._mail_buf[:2]
                            else:
                                del self._mail_buf[:1]
                            continue
                        if len(self._mail_buf) < length:
                            break
                        msg = bytes(self._mail_buf[:length])
                        del self._mail_buf[:length]
                        if len(msg) >= 8:
                            self._on_native(struct.unpack_from('<H', msg, 2)[0], msg[8:])
        except (EOFError, OSError) as exc:
            if not self.stop.is_set():
                self.error = type(exc).__name__
                self.connected = False
        finally:
            with self.cv:
                self.cv.notify_all()

    def _on_native(self, mid, body):
        self.rx_messages += 1
        if mid == 60007:
            self._on_reply(body)
        elif mid == 1501 and len(body) >= 12:
            try:
                origin, _code, _flag, size = struct.unpack_from('<IiHH', body, 0)
                self.last_tip = (origin, body[12:12 + size].decode('utf-8', 'replace'))
            except (struct.error, UnicodeError):
                pass
        elif mid == 1705 and len(body) >= 9:
            self.scene_id, self.map_id = struct.unpack_from('<II', body, 0)
            self.started = True
        elif mid == 1550 and len(body) >= 12:
            x, y = struct.unpack_from('<hh', body, 8)
            self.x, self.y, self.pos_known = x, y, True
        elif mid == 1554 and len(body) >= 12:
            owner, x, y = struct.unpack_from('<Ihh', body, 0)
            if owner == self.object_id:
                self.x, self.y, self.pos_known = x, y, True
        elif mid == 1564 and len(body) >= 2:
            count = struct.unpack_from('<H', body, 0)[0]
            offset = 2
            for _ in range(count):
                if offset + 12 > len(body):
                    break
                owner, ex, ey, _speed, _dir, _kind = struct.unpack_from('<IhhhBB', body, offset)
                offset += 12
                if owner == self.object_id:
                    self.x, self.y, self.pos_known = ex, ey, True
        with self.cv:
            self.cv.notify_all()

    def _on_reply(self, body):
        try:
            size = struct.unpack_from('<H', body, 0)[0]
            value = json.loads(body[2:2 + size].decode('utf-8'))
        except (struct.error, ValueError, UnicodeError):
            return
        rid = value.get('request_id')
        now = time.monotonic()
        with self.cv:
            if rid and rid in self.pending:
                started = self.pending.pop(rid)
                self.latencies.append((value.get('action') or 'unknown', (now - started) * 1000))
            self.latest = value
            if value.get('room'):
                self.room_id = value['room'].get('room_id', self.room_id)
                self.room_code = value['room'].get('code', self.room_code)
                self.phase = value['room'].get('phase', self.phase)
            self.replies[rid] = value
            self.cv.notify_all()

    # ---------------- protocol ----------------
    def request(self, action, timeout=10.0, **fields):
        self._seq += 1
        rid = f'{self.index}-{self._seq}'
        request = {'v': 1, 'request_id': rid, 'action': action}
        request.update(fields)
        raw = json.dumps(request, separators=(',', ':')).encode('utf-8')
        with self.cv:
            self.pending[rid] = time.monotonic()
        self.ws.send(frame(60006, struct.pack('<H', len(raw)) + raw))
        deadline = time.monotonic() + timeout
        with self.cv:
            while rid not in self.replies:
                if not self.connected:
                    raise ConnectionError('disconnected while waiting for ' + action)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.pending.pop(rid, None)
                    raise TimeoutError(f'{action} reply timeout tip={self.last_tip}')
                self.cv.wait(remaining)
            return self.replies.pop(rid)

    def fire(self, action, **fields):
        """Send a rooms-v1 request whose reply is intentionally state-polled."""
        self._seq += 1
        rid = f'{self.index}-{self._seq}'
        request = {'v': 1, 'request_id': rid, 'action': action}
        request.update(fields)
        raw = json.dumps(request, separators=(',', ':')).encode('utf-8')
        self.ws.send(frame(60006, struct.pack('<H', len(raw)) + raw))
        return rid

    def native(self, mid, body=b''):
        self.ws.send(frame(mid, body))

    def send_input(self, mid, body):
        if not self.connected:
            return
        self.ws.send(frame(mid, body))
        self.input_sent += 1

    def status(self, timeout=5.0):
        return self.request('status', timeout=timeout)

    def close(self):
        self.stop.set()
        if self.ws is not None:
            self.ws.close()


class Scenario:
    def __init__(self, args):
        self.args = args
        self.host = args.host
        self.port = args.port
        self.metrics_url = f'http://{args.host}:{args.metrics_port}/b5/metrics'
        self.players = []
        self.rng = random.Random(args.seed)
        self.errors = []
        self.timeline = []

    # ------------- metrics -------------
    def scrape(self, reset=False):
        url = self.metrics_url + ('?reset=1' if reset else '')
        with urllib.request.urlopen(url, timeout=5) as resp:
            return json.loads(resp.read())

    def sample_loop(self, stop, interval=1.0):
        while not stop.wait(interval):
            try:
                snap = self.scrape()
                self.timeline.append((time.time(), snap.get('rss_mb'), snap.get('gauges', {}),
                                      snap.get('histograms', {})))
            except Exception:
                pass

    # ------------- setup -------------
    def connect_all(self):
        creds = json.loads(open(self.args.credentials, encoding='utf-8').read())
        if self.args.players > len(creds):
            raise SystemExit(f'need {self.args.players} credentials, have {len(creds)}')
        selected = creds[:self.args.players]
        results = {}
        lock = threading.Lock()

        def connect(index, cred):
            player = Player(index, cred, self.host, self.port, random.Random(self.args.seed + index))
            try:
                if self.args.http_login:
                    status, payload, set_cookie = http_login(self.host, self.port,
                                                             cred['username'], self.args.password)
                    if status != 200 or not payload.get('success'):
                        raise RuntimeError(f'login {status} {payload.get("message")}')
                    player.cookie = set_cookie.split(';', 1)[0]
                    player.login_token = payload['loginToken']
                else:
                    player.cookie = f'{self.args.cookie_name}={cred["cookie"]}'
                player.auth_and_gate()
                # Wait for lobby synchronization frames before using rooms-v1.
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and player.rx_messages == 0:
                    time.sleep(0.01)
                player.fire('asset_hello', protocol=1)
                reply = player.status(timeout=20)
                if not reply.get('ok'):
                    raise RuntimeError('asset_hello rejected')
                with lock:
                    results[index] = player
            except Exception as exc:
                with lock:
                    self.errors.append(f'{cred["username"]}: {type(exc).__name__}: {exc}')
                player.close()

        threads = []
        worker_count = max(1, min(self.args.connect_workers, len(selected)))
        queue = list(enumerate(selected))
        queue_lock = threading.Lock()

        def worker():
            while True:
                with queue_lock:
                    if not queue:
                        return
                    index, cred = queue.pop(0)
                connect(index, cred)
                time.sleep(self.args.connect_delay)

        for _ in range(worker_count):
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join(timeout=120)
        self.players = [results[i] for i in sorted(results)]
        if self.errors:
            raise SystemExit('connect failures:\n' + '\n'.join(self.errors[:10]))
        if len(self.players) != self.args.players:
            raise SystemExit(f'connected {len(self.players)}/{self.args.players}')

    def assign_rooms(self):
        size = self.args.team_size * 2
        rooms = []
        for start in range(0, len(self.players), size):
            members = self.players[start:start + size]
            if len(members) == size:
                rooms.append(members)
        self.rooms = rooms

    def setup_room(self, members):
        owner = members[0]
        reply = owner.request('create', mode=self.args.mode, team_size=self.args.team_size,
                              name=f'b5-{owner.index}')
        if not reply.get('ok'):
            raise RuntimeError('create failed: ' + json.dumps(reply.get('error')))
        code = reply['room']['code']
        room_id = reply['room']['room_id']
        self.room_members[room_id] = members
        for player in members[1:]:
            joined = player.request('join', code=code)
            if not joined.get('ok'):
                raise RuntimeError('join failed: ' + json.dumps(joined.get('error')))
        for player in members:
            ready = player.request('ready', ready=True)
            if not ready.get('ok'):
                raise RuntimeError('ready failed: ' + json.dumps(ready.get('error')))
        # Different GATE threads process ready concurrently; the owner may not
        # begin selection until every seat is committed as ready.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            seats = (members[0].status().get('room') or {}).get('seats') or []
            ready_ids = {s['account_id'] for s in seats if s.get('ready')}
            if all(p.profile in ready_ids for p in members):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError('seats never became ready')
        owner.native(602, struct.pack('<BI', 24, 0))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            phase = (members[0].status().get('room') or {}).get('phase')
            if phase == 'selecting':
                break
            owner.native(602, struct.pack('<BI', 24, 0))
            time.sleep(0.1)
        else:
            raise RuntimeError('selection never started')
        for player in members:
            player.native(614, struct.pack('<I', room_id))
        # Wait for the server to resolve requirements, then acknowledge.
        deadline = time.monotonic() + 30
        assets = None
        for player in members:
            while time.monotonic() < deadline:
                snap = player.status()
                if snap.get('assets'):
                    assets = snap['assets']
                    break
                time.sleep(0.1)
            if assets:
                break
        if not assets:
            raise RuntimeError('assets_required never arrived')
        for player in members:
            player.fire('battle_ready', manifest=assets['manifest'],
                       config=assets['config'], ready=True)
        deadline = time.monotonic() + 15
        acked = False
        while time.monotonic() < deadline:
            snap = members[0].status()
            room = snap.get('room') or {}
            assets_now = snap.get('assets') or {}
            if room.get('phase') == 'battle':
                acked = True
                break
            if assets_now.get('phase') in ('ready', 'timed_out', 'skipped', 'unavailable'):
                acked = True
                if assets_now.get('phase') == 'timed_out':
                    self.errors.append('readiness timed_out before battle start')
                break
            time.sleep(0.05)
        if not acked:
            raise RuntimeError('readiness never reached a terminal phase')
        # Wait for start frame, then enter.
        deadline = time.monotonic() + 30
        for player in members:
            while not player.started and time.monotonic() < deadline:
                if player.error:
                    raise RuntimeError('start failed: ' + player.error)
                player.status()
                time.sleep(0.05)
        for player in members:
            if not player.started:
                raise RuntimeError('battle start timeout')
            player.object_id = self._object_id(player)
            player.camp = 1 if player.object_id <= self.args.team_size else 2
            player.native(605, struct.pack('<IIII', player.scene_id, player.profile, 0, 100))
            player.native(552, struct.pack('<I', player.scene_id))
        # Let the last entry packets arrive.
        time.sleep(0.3)

    def _object_id(self, player):
        # Runtime object ids are assigned by the server from the room ordering.
        # Recover the stable slot from the entry self snapshot when available;
        # otherwise fall back to the position in the room's seat list.
        members = self.room_members[player.room_id]
        return members.index(player) + 1

    def setup_all(self):
        self.room_members = {}
        errors = []
        lock = threading.Lock()

        def run(members):
            try:
                self.setup_room(members)
            except Exception as exc:
                with lock:
                    errors.append(f'room {members[0].index}: {type(exc).__name__}: {exc}')

        threads = [threading.Thread(target=run, args=(members,), daemon=True)
                   for members in self.rooms]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)
        if errors:
            raise SystemExit('room setup failures:\n' + '\n'.join(errors[:10]))

    # ------------- combat -------------
    def combat(self, duration):
        started = time.time()
        next_input = {p.index: 0.0 for p in self.players}
        shot = 0
        slow = None
        if self.args.slow_client_seconds > 0 and self.players:
            slow = self.players[-1]
            slow.read_pause_until = time.monotonic() + self.args.slow_client_seconds
        reconnect_at = time.time() + max(1.0, duration * 0.5)
        reconnected = False
        while time.time() - started < duration:
            now = time.time()
            for player in self.players:
                if not player.connected:
                    continue
                if now < next_input[player.index]:
                    continue
                next_input[player.index] = now + (1.0 / max(0.1, self.args.input_hz))
                x, y = player.x, player.y
                direction = (shot + player.object_id) % 8
                player.send_input(501, struct.pack('<HHBI', x, y, direction, player.scene_id))
                if shot % 3 == 0:
                    target = (player.object_id + self.args.team_size
                              if player.camp == 1 else player.object_id - self.args.team_size)
                    player.send_input(503, struct.pack('<IIBhh', player.scene_id, target, 0,
                                                       x + 160, y))
                shot += 1
            if (not reconnected and self.args.reconnect_percent > 0
                    and time.time() >= reconnect_at):
                reconnected = True
                self.reconnect_subset()
            time.sleep(1.0 / 60.0)

    def reconnect_subset(self):
        count = max(1, int(len(self.players) * self.args.reconnect_percent / 100))
        chosen = self.players[:count]
        for player in chosen:
            for attempt in range(3):
                try:
                    player.close()
                    time.sleep(1.0)
                    player.stop = threading.Event()
                    player.inbox.clear()
                    player.replies.clear()
                    player.pending.clear()
                    player.connected = False
                    player.started = False
                    player.error = ''
                    # The original native game token is valid for an hour; the
                    # web grant used for AUTH is short-lived, so reconnect skips AUTH.
                    player.connect_gate()
                    deadline = time.monotonic() + 10
                    while not player.started and time.monotonic() < deadline:
                        if not player.connected:
                            raise ConnectionError('gate closed during reconnect')
                        player.status(timeout=8)
                        time.sleep(0.1)
                    if player.started:
                        player.native(605, struct.pack('<IIII', player.scene_id, player.profile, 0, 100))
                        player.native(552, struct.pack('<I', player.scene_id))
                        break
                except Exception as exc:
                    if attempt == 2:
                        self.errors.append(
                            f'reconnect {player.username}: {type(exc).__name__}: {exc}')
                    else:
                        time.sleep(1.0)

    # ------------- report -------------
    def report(self, phase, snap, wall):
        hist = snap.get('histograms', {})
        counters = snap.get('counters', {})
        gauges = snap.get('gauges', {})
        cpu_total = snap.get('cpu_s')
        prev_cpu = getattr(self, 'last_cpu', None)
        prev_wall = getattr(self, 'last_wall', time.time())
        now_wall = time.time()
        cpu_delta = (cpu_total - prev_cpu) if (cpu_total is not None and prev_cpu is not None) else None
        wall_delta = max(1e-6, now_wall - prev_wall)
        self.last_cpu, self.last_wall = cpu_total, now_wall
        latencies = []
        by_action = {}
        for p in self.players:
            for action, value in p.latencies[p.latency_reported:]:
                latencies.append(value)
                by_action.setdefault(action, []).append(value)
            p.latency_reported = len(p.latencies)
        gaps = [p.peak_gap * 1000 for p in self.players]
        return {
            'phase': phase,
            'wall_s': round(wall, 2),
            'players': len(self.players),
            'rooms': len(getattr(self, 'rooms', [])),
            'server': {
                'rss_mb': snap.get('rss_mb'),
                'cpu_s': cpu_total,
                'cpu_delta_s': round(cpu_delta, 3) if cpu_delta is not None else None,
                'cpu_cores': round(cpu_delta / wall_delta, 2) if cpu_delta is not None else None,
                'gauges': gauges,
                'counters': counters,
                'histograms': hist,
            },
            'client': {
                'request_ms': {q: round(percentile(latencies, v), 2)
                               for q, v in (('p50', .5), ('p95', .95), ('p99', .99))} if latencies else {},
                'request_count': len(latencies),
                'by_action': {name: {'n': len(values),
                                     'p95': round(percentile(values, .95), 2)}
                              for name, values in sorted(by_action.items())},
                'max_rx_gap_ms': round(max(gaps or [0]), 1),
                'errors': len(self.errors),
                'disconnects': sum(1 for p in self.players if not p.connected),
            },
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='10.203.30.50')
    ap.add_argument('--port', type=int, default=19400)
    ap.add_argument('--metrics-port', type=int, default=19401)
    ap.add_argument('--credentials', default='/home/ubuntu/b5/clients.json')
    ap.add_argument('--players', type=int, default=10)
    ap.add_argument('--team-size', type=int, default=5)
    ap.add_argument('--mode', default='occupy_desert')
    ap.add_argument('--seed', type=int, default=5005)
    ap.add_argument('--idle-seconds', type=float, default=10)
    ap.add_argument('--warmup', type=float, default=10)
    ap.add_argument('--duration', type=float, default=60)
    ap.add_argument('--input-hz', type=float, default=8)
    ap.add_argument('--connect-workers', type=int, default=16)
    ap.add_argument('--connect-delay', type=float, default=0.0)
    ap.add_argument('--http-login', action='store_true')
    ap.add_argument('--cookie-name', default='b5_web_session')
    ap.add_argument('--password', default='b5pass123')
    ap.add_argument('--reconnect-percent', type=float, default=0)
    ap.add_argument('--slow-client-seconds', type=float, default=0)
    ap.add_argument('--connect-only', action='store_true')
    ap.add_argument('--json-out', default='')
    args = ap.parse_args()

    if args.players % (args.team_size * 2):
        raise SystemExit('players must be a multiple of 2*team-size')
    scenario = Scenario(args)
    results = []
    t0 = time.perf_counter()
    scenario.scrape(reset=True)
    scenario.connect_all()
    connect_wall = time.perf_counter() - t0
    idle_start = time.perf_counter()
    time.sleep(args.idle_seconds)
    results.append(scenario.report('idle', scenario.scrape(reset=True),
                                   time.perf_counter() - idle_start))
    if args.connect_only:
        for player in scenario.players:
            player.close()
        out = {
            'environment': {'host': args.host, 'port': args.port, 'players': args.players},
            'connect_wall_s': round(connect_wall, 2),
            'phases': results,
            'errors': scenario.errors[:20],
        }
        print(json.dumps(out, indent=2))
        if args.json_out:
            with open(args.json_out, 'w', encoding='utf-8') as handle:
                handle.write(json.dumps(out, indent=2) + '\n')
        return 0
    scenario.assign_rooms()
    setup_start = time.perf_counter()
    scenario.scrape(reset=True)
    scenario.setup_all()
    results.append(scenario.report('setup', scenario.scrape(reset=True),
                                   time.perf_counter() - setup_start))
    stop = threading.Event()
    sampler = threading.Thread(target=scenario.sample_loop, args=(stop,), daemon=True)
    sampler.start()
    scenario.scrape(reset=True)
    scenario.combat(args.warmup)
    warm = scenario.report('warmup', scenario.scrape(reset=True), args.warmup)
    results.append(warm)
    combat_start = time.perf_counter()
    scenario.scrape(reset=True)
    scenario.combat(args.duration)
    results.append(scenario.report('steady', scenario.scrape(reset=True),
                                   time.perf_counter() - combat_start))
    stop.set()
    # Leave rooms so the next stage starts from a clean worker state.
    for player in scenario.players:
        try:
            if player.connected and player.started:
                player.native(602, struct.pack('<BI', 1, 0))
        except Exception:
            pass
    time.sleep(0.5)
    for player in scenario.players:
        player.close()
    out = {
        'environment': {'host': args.host, 'port': args.port, 'players': args.players,
                        'team_size': args.team_size, 'mode': args.mode, 'seed': args.seed,
                        'duration': args.duration, 'warmup': args.warmup},
        'connect_wall_s': round(connect_wall, 2),
        'phases': results,
        'errors': scenario.errors[:20],
        'timeline_samples': len(scenario.timeline),
        'timeline': [{'ts': round(t, 3), 'rss_mb': rss} for t, rss, _g, _h in scenario.timeline],
    }
    text = json.dumps(out, indent=2)
    print(text)
    if args.json_out:
        with open(args.json_out, 'w', encoding='utf-8') as handle:
            handle.write(text + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
