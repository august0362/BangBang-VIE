"""HTML5 browser transport for the existing Bang Bang AUTH/GATE/CHAT server.

This module relays native Sixcube bytes. It never creates native replies or
implements game rules. The web cookie and the native login must belong to the
same account. M4 adds source-verified combat inputs and the native result close
request. The native server still validates the scene, actor and game rules.
M8 adds bounded native outside-battle requests after the same authenticated
GATE synchronization. Prices, inventory, tank ownership and Guild authority
are still decided only by the current native handlers.

Handler integration::

    session = STORE.session_from_cookie(self._cookie())
    return handle_websocket(self, session=session, store=STORE)

The URL is /html5/ws?role=AUTH, GATE or CHAT. No client-provided target address
is accepted. TCP_DESTINATION is a server-side constant; tests may replace it
with another loopback listener in their isolated process.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import socket
import ssl
import struct
import threading
import time
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit
from bangbang.network.battle_motion import MotionRelay
from bangbang.network.combat_codecs import (
    AUTO_BASIC_INPUT, BURST_HERE_INPUT, COPY_ULT_INPUT, DROP_COPY_INPUT, COPY_LONG_SAT_PRESS,
    COPY_LONG_SAT_DRAG, LONG_SAT_INPUTS, MAP_PING_REQUEST, SKILL_UPGRADE_REQUEST,
    read_map_ping, read_skill_upgrade,
)
from bangbang.services import client_build
from bangbang.services import perf_metrics as perf

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TCP_DESTINATION = ("127.0.0.1", 49119)
MAX_FRAME = 1024 * 1024
SESSION_CHECK_INTERVAL = 5.0
CLIENT_IDLE_TIMEOUT = 90.0
_active_lock = threading.Lock()
_active_sockets: dict[str, set[tuple[socket.socket, object, str]]] = {}
_reservations: dict[str, int] = {}
MAX_CONNECTIONS = int(os.environ.get('BB_WS_MAX_CONNECTIONS', '120'))
MAX_ACCOUNT_CONNECTIONS = int(os.environ.get('BB_WS_MAX_ACCOUNT_CONNECTIONS', '6'))
BATTLE_QUIC = None


def active_usernames() -> set[str]:
    with _active_lock:
        return {u for u, entries in _active_sockets.items() if entries}


def _close_entries(entries, reason: str) -> int:
    closed_count = 0
    for sock, stop_fn, _ in entries:
        try:
            stop_fn()
        except Exception:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        closed_count += 1
    return closed_count


def kick_username(username: str, reason: str = 'Tài khoản đã bị ngắt kết nối bởi quản trị viên.') -> int:
    from bangbang.services.character_service import invalidate_web_sessions
    invalidate_web_sessions(username=username)
    with _active_lock:
        entries = list(_active_sockets.get(username, ()))
    return _close_entries(entries, reason)


def kick_cookie(cookie: str) -> int:
    from bangbang.services.character_service import invalidate_web_sessions
    invalidate_web_sessions(cookie=cookie)
    with _active_lock:
        entries = [entry for sockets in _active_sockets.values() for entry in sockets if entry[2] == cookie]
    return _close_entries(entries, 'Phiên đã đăng xuất.')


def kick_all(*, except_usernames: set[str] | frozenset[str] = frozenset(), reason: str = 'Server bảo trì.') -> int:
    entries: list[tuple[socket.socket, object, str]] = []
    with _active_lock:
        for uname, sock_set in _active_sockets.items():
            if uname not in except_usernames:
                entries.extend(sock_set)
    return _close_entries(entries, reason)
# Only operations exposed by the current outside-match UI. No chat messages,
# arbitrary native commands, alternate TCP targets or authentication shortcuts.
M8_MESSAGES = frozenset((60000, 60002, 60004, 60006, 60008, 60010, 60014, 350, 556, 557, 68, 69, 75, 76, 77, 78, 79, 88, 153, 155, 156, 157, 158, 159, 166, 200, 203, 204, 207, 210, 250, 304, 558,
                        320, 321, 322, 423, 424, 425, 426, 427, 430,
                        651, 652, 653, 654, 655, 656, 657, 658, 659, 660, 662, 663, 665, 666, 668, 669, 670, 672, 778))
ALLOWED_MESSAGES = {
    "AUTH": frozenset((51, 52)),
    "GATE": frozenset((52, 54, 56, 61, 72, 165, 215, 501, 503, 509, 510, 512, 514, 552,
                       600, 601, 602, 605, 607, 610, 611, 613, 614, MAP_PING_REQUEST, SKILL_UPGRADE_REQUEST)) | M8_MESSAGES,
    "CHAT": frozenset((54, 60)),
}


class WebSocketError(ValueError):
    def __init__(self, message, code=1002):
        super().__init__(message)
        self.code = code


def _read_exact(stream, n):
    result = bytearray()
    while len(result) < n:
        chunk = stream.read(n - len(result))
        if not chunk:
            raise EOFError("Socket closed")
        result.extend(chunk)
    return bytes(result)


def _pack_ws(payload, opcode=2):
    n = len(payload)
    if n < 126:
        header = bytes((0x80 | opcode, n))
    elif n <= 65535:
        header = bytes((0x80 | opcode, 126)) + struct.pack("!H", n)
    else:
        header = bytes((0x80 | opcode, 127)) + struct.pack("!Q", n)
    return header + payload


def _read_ws(stream):
    """Read one masked RFC 6455 frame, leaving message reassembly to the relay."""
    first, second = _read_exact(stream, 2)
    final, opcode = bool(first & 0x80), first & 0x0F
    if first & 0x70 or opcode not in (0, 1, 2, 8, 9, 10):
        raise WebSocketError("Unsupported WebSocket flags or opcode")
    if not second & 0x80:
        raise WebSocketError("Client frames must be masked")
    n = second & 127
    if n == 126:
        n, = struct.unpack("!H", _read_exact(stream, 2))
        if n < 126:
            raise WebSocketError("Noncanonical WebSocket length")
    elif n == 127:
        n, = struct.unpack("!Q", _read_exact(stream, 8))
        if n <= 65535 or n >= 1 << 63:
            raise WebSocketError("Invalid WebSocket length")
    if n > MAX_FRAME:
        raise WebSocketError("WebSocket message too large", 1009)
    if opcode in (8, 9, 10) and (not final or n > 125):
        raise WebSocketError("Invalid WebSocket control frame")
    key = _read_exact(stream, 4)
    payload = _read_exact(stream, n)
    if n:
        mask = (key * ((n + 3) // 4))[:n]
        payload = (int.from_bytes(payload, "big") ^ int.from_bytes(mask, "big")).to_bytes(n, "big")
    return final, opcode, payload


def _validate_close(payload):
    if len(payload) == 1:
        raise WebSocketError("Invalid close payload")
    if len(payload) >= 2:
        code, = struct.unpack_from("!H", payload)
        if code not in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010,
                        1011, 1012, 1013, 1014) and not 3000 <= code <= 4999:
            raise WebSocketError("Invalid close status")
        try:
            payload[2:].decode("utf-8")
        except UnicodeError as exc:
            raise WebSocketError("Invalid close text", 1007) from exc


def _same_origin(handler):
    origin = handler.headers.get("Origin")
    host = handler.headers.get("Host", "")
    if not origin or not host:
        return False
    try:
        parsed = urlsplit(origin)
        peer = getattr(handler, "client_address", ("", 0))[0]
        forwarded_proto = (handler.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        is_https = isinstance(handler.connection, ssl.SSLSocket) or (
            peer in ("127.0.0.1", "::1") and forwarded_proto == "https"
        )
        scheme = "https" if is_https else "http"
        return (parsed.scheme == scheme and parsed.netloc.lower() == host.lower()
                and parsed.username is None and not parsed.path.rstrip("/")
                and not parsed.query and not parsed.fragment)
    except ValueError:
        return False


def _requested_role(path):
    parsed = urlsplit(path)
    query = parse_qs(parsed.query, keep_blank_values=True)
    values = query.get("role", [])
    if (parsed.path != "/html5/ws" or not {"role"} <= set(query) <= {"role", "build"}
            or len(values) != 1 or values[0] not in ALLOWED_MESSAGES):
        raise ValueError("A single AUTH, GATE or CHAT role is required")
    return values[0]


class SessionLease:
    """Read the current cookie without extending its lifetime during idle polls.

    The HTTP login/session endpoints retain their existing renewal semantics.
    No password, token or cookie is emitted to a log by this module.
    """
    def __init__(self, session, store):
        self.username = session["username"]
        self.cookie = session["cookie"]
        self.database = getattr(store, "path", None)
        self.store = store
        self._active_ok = False
        self._active_checked_at = 0.0

    def _row(self, sql, args):
        from bangbang.persistence import storage
        with storage.connection(self.database) as db:
            return db.execute(sql, args).fetchone()

    def active(self, force=False):
        checked_at = time.monotonic()
        if not force and self._active_ok and (checked_at - self._active_checked_at) < SESSION_CHECK_INTERVAL:
            return True
        from bangbang.persistence import storage
        with storage.connection(self.database) as db:
            now = time.time()
            row = db.execute("SELECT username FROM sessions WHERE cookie=? AND exp>? AND absolute_exp>? LIMIT 1",
                             (self.cookie, now, now)).fetchone()
            ok = row is not None and row[0] == self.username and self.store._active(db, self.username)
        self._active_ok = ok
        self._active_checked_at = checked_at
        return ok

    def owns_token(self, token):
        session = self.store.session_from_token(token, expected_username=self.username)
        return session is not None and secrets.compare_digest(session['cookie'], self.cookie)

    def profile_owner(self, ident):
        row = self._row("SELECT username FROM characters WHERE profile_id=?", (ident,))
        return row[0] if row is not None else None


class NativeGuard:
    """Frame and constrain C->S bytes; retain native authentication decisions."""
    def __init__(self, role, lease):
        self.role = role
        self.lease = lease
        self.buffer = bytearray()
        self.role_started = False
        self.bound_profile = None
        self.enter_sent = False
        self.ready_sent = False
        self.sync_sent = False

    def feed(self, data):
        self.buffer.extend(data)
        out = []
        while len(self.buffer) >= 2:
            length, = struct.unpack_from("<H", self.buffer)
            if length < 8:
                raise WebSocketError("Invalid Sixcube frame length")
            if len(self.buffer) < length:
                break
            frame = bytes(self.buffer[:length])
            del self.buffer[:length]
            mid, = struct.unpack_from("<H", frame, 2)
            self._validate(mid, frame[8:])
            out.append(frame)
        return out

    def _validate(self, mid, body):
        if mid not in ALLOWED_MESSAGES[self.role]:
            raise WebSocketError("Message outside the HTML5 connection role", 1008)
        try:
            self._validate_body(mid, body)
        except WebSocketError:
            raise
        except (ValueError, UnicodeError, struct.error, IndexError) as exc:
            # Never disclose an account identifier or credential from input.
            raise WebSocketError("Invalid native message", 1008) from exc

    def _validate_body(self, mid, body):
        from bangbang.services import character_service as characters
        if self.role == "AUTH":
            if mid == 52:
                # VersionCheckMessage: 3 u32 followed by one u16-length UTF-8 string.
                struct.unpack_from("<III", body)
                characters.read_string(body, 12)
                if b"curVersion" not in body:
                    raise WebSocketError("AUTH version discriminator required", 1008)
                self.role_started = True
                return
            if not self.role_started:
                raise WebSocketError("AUTH must start with its version request", 1008)
            values, pos = [], 1
            for _ in range(8):
                value, pos = characters.read_string(body, pos)
                values.append(value)
            struct.unpack_from("<I", body, pos)  # clientSid, present in the AS3 schema.
            username, token = values[:2]
            if username != self.lease.username or not self.lease.owns_token(token):
                raise WebSocketError("Invalid native login grant for web session", 1008)
            return

        if self.role == "GATE":
            if mid == 52:
                struct.unpack_from("<III", body)
                characters.read_string(body, 12)
                if b"curVersion" in body:
                    raise WebSocketError("AUTH discriminator on GATE connection", 1008)
                self.role_started = True
                return
            if mid == 61:
                self.role_started = True
                return
            if not self.role_started:
                # Native UNKNOWN+C54 means CHAT, not GATE.
                raise WebSocketError("GATE must start with C52 or C61", 1008)

        if mid == 54:
            ident, _ = characters.bind(body)
            owner = self.lease.profile_owner(ident)
            if owner is None or not secrets.compare_digest(owner, self.lease.username):
                raise WebSocketError("Character does not belong to the web session", 1008)
            if self.bound_profile is not None and self.bound_profile != ident:
                raise WebSocketError("Native identity cannot change on this connection", 1008)
            self.bound_profile = ident
            self.role_started = True
            return
        if self.bound_profile is None:
            raise WebSocketError("Native account must bind first", 1008)
        if self.role == "CHAT" and mid == 60:
            # SystemHeartBeat.writeToStream emits UINT64 lowpart then hipart.
            # Native CHAT ignores the clock value, but the HTML5 wire shape
            # must still match the verified AS3 schema.
            if len(body) != 8:
                raise WebSocketError("C60 requires its native u64 clock", 1008)
            struct.unpack("<II", body)
            return
        if self.role == "GATE":
            if mid == 56:
                # The current native server checks UUID and permits accountId=0
                # or this bound profile. Do not invent an ID from a message number.
                self.enter_sent = True
            elif mid == 72:
                if not self.enter_sent:
                    raise WebSocketError("C56 must precede C72", 1008)
                self.ready_sent = True
            elif mid == 165:
                if not self.ready_sent:
                    raise WebSocketError("C72 must precede C165", 1008)
                self.sync_sent = True
            else:
                if not self.sync_sent:
                    raise WebSocketError("Lobby synchronization must precede room actions", 1008)
                if mid in M8_MESSAGES:
                    self._validate_m8(mid, body)
                elif mid in (501, 503, 510, 514, 613):
                    self._validate_m4(mid, body)
                else:
                    self._validate_m3(mid, body)

    def _validate_m4(self, mid, body):
        """Constrain input shape, without interpreting or simulating gameplay.

        Sources: TankActions.handle / Notify battle requests in native AS3.
        The C503 target is an object ID, not an account or tank template ID.
        Valid ordinary C501 steps do not receive a positive position ACK.
        """
        lengths = {501: 9, 503: 13, 510: 12, 514: 8, 613: 0}
        extended_cast = mid == 503 and len(body) == 14
        if len(body) != lengths[mid] and not extended_cast:
            raise ValueError("M4 payload length")
        if mid == 613:
            return  # Native handler checks that this account's match has ended.
        if mid == 501:
            _, _, direction, scene = struct.unpack("<HHBI", body)
            if direction > 8:
                raise ValueError("C501 direction")
        elif mid == 503:
            scene, _, slot, _, _ = struct.unpack_from("<IIBhh", body)
            # Native Guild uses slot4. Ownership, selected skill, control and
            # cooldown are still checked by the authenticated native actor.
            if slot not in (0, 1, 2, 4, 10):
                raise ValueError("C503 outside native tank/Guild inputs")
            # Option byte: slot2 Long Sat input, or slot0 0x01 = auto-fire basic
            # (visual_fixes autoFire; battle_runtime reads it as auto_basic),
            # Slot 1: give up, copy an ultimate, press/drag a borrowed Long Sat, or Panther's burst on the spot.
            if extended_cast and not ((slot == 2 and body[13] in LONG_SAT_INPUTS)
                                      or (slot == 0 and body[13] == AUTO_BASIC_INPUT)
                                      or (slot == 1 and body[13] in (DROP_COPY_INPUT, COPY_ULT_INPUT, COPY_LONG_SAT_PRESS, COPY_LONG_SAT_DRAG, BURST_HERE_INPUT))):
                raise ValueError("C503 option byte")
        else:
            scene, = struct.unpack_from("<I", body)
        if not scene:
            raise ValueError("Scene ID required")

    def _validate_m3(self, mid, body):
        """Validate wire shape/identity; the native server owns all game rules.

        Schema sources: protocol_m3_rooms.json and protocol_m3_scene.json.
        C215 is per-match selection. M8 C200 is a separate garage request.
        """
        if mid == MAP_PING_REQUEST:
            read_map_ping(body)
            return
        if mid == SKILL_UPGRADE_REQUEST:
            read_skill_upgrade(body)
            return
        from bangbang.services import character_service as characters
        lengths = {215: 13, 509: 4, 552: 4, 601: 18, 602: 5, 605: 16,
                   607: 5, 610: 1, 611: 0, 614: 4}
        if mid == 512:
            if len(body) not in (4, 5):
                raise ValueError("M3 payload length")
            if not struct.unpack_from("<I", body, 0)[0]:
                raise ValueError("Scene ID required")
            if len(body) == 5 and body[4] not in (0, 1):
                raise ValueError("Surrender vote required")
            return
        if mid == 600:
            struct.unpack_from("<BBII", body)
            _, pos = characters.read_string(body, 10)
            if len(body) != pos + 4:
                raise ValueError("C600 length")
            struct.unpack_from("<I", body, pos)
        elif mid not in lengths or len(body) != lengths[mid]:
            raise ValueError("M3 payload length")
        if mid == 215:
            scene, tank, container, _ = struct.unpack("<IIIB", body)
            if not scene or not tank or container != 0:
                raise ValueError("C215 scene/tank/container")
        elif mid == 610:
            if body[0] not in (1, 2, 9):
                raise ValueError('C610 room type')
        elif mid == 602:
            op, target = struct.unpack("<BI", body)
            if op not in (1, 2, 3, 4, 24) or target not in (0, self.bound_profile):
                raise ValueError("C602 operation")
        elif mid == 605:
            scene, account, _, loaded = struct.unpack("<IIII", body)
            if not scene or account != self.bound_profile or loaded > 100:
                raise ValueError("C605 identity/progress")
        elif mid in (509, 512, 552, 614):
            if not struct.unpack("<I", body)[0]:
                raise ValueError("Scene ID required")

    def _validate_m8(self, mid, body):
        """Bound the reviewed wire schema; never duplicate economy/game rules.

        Sources: tank_upgrade.py, tank_skins.py, cosmetic_shop.py,
        crystals.py, player_settings.py, guilds.py and guild_protocol.py.
        These are exact unpadded frames emitted by the HTML5 encoders.
        """
        if mid in (350, 556, 557):
            if body:
                raise ValueError('World Boss request must have an empty body')
            return
        if mid == 60002:
            from bangbang.services.world_boss_service import validate_meta_request
            validate_meta_request(body)
            return
        if mid == 60000:
            # Explicit M29 HTML5-only mail-v1 extension, not guessed C271 ABI.
            # This parser checks framing/types only; GATE owns profile/economy.
            from bangbang.services.mail_service import decode_request
            decode_request(body)
            return
        if mid == 60006:
            from bangbang.services.room_service import decode_request
            decode_request(body)
            return
        if mid == 60004:
            # M32 versioned HTML5 economy: native C151/156/162 stay unchanged.
            from bangbang.services.economy_service import decode_request
            decode_request(body)
            return
        if mid == 60008:
            # M45 shop-v1 has its own strict schema; C250 stays unchanged.
            from bangbang.services.normal_shop_service import decode_request
            decode_request(body)
            return
        if mid == 60010:
            from bangbang.services.quest_service import decode_request
            decode_request(body)
            return
        if mid == 60014:
            from bangbang.services.social_service import decode_request
            decode_request(body)
            return
        pos = 0

        def read(fmt):
            nonlocal pos
            values = struct.unpack_from('<' + fmt, body, pos)
            pos += struct.calcsize('<' + fmt)
            return values[0] if len(values) == 1 else values

        def string(limit=200, empty=False):
            nonlocal pos
            size = read('H')
            if size > limit or (not empty and not size) or pos + size > len(body):
                raise ValueError('M8 string size')
            value = body[pos:pos + size].decode('utf-8')
            pos += size
            return value

        def board():
            ident = read('I')
            if not 1 <= ident <= 255:
                raise ValueError('M8 board identifier')
            return ident

        if mid == 78:
            # RequestBuyThew: bounded native GoodsCoinVal vector. The server
            # owns the actual price, coin choice, balances and purchase phase.
            if read('H') != 1:
                raise ValueError('C78 coin vector size')
            coin, amount = read('Ii')
            if coin not in range(1, 7) or amount < 0:
                raise ValueError('C78 coin vector')
        elif mid==166:
            string(limit=200)  # Owned persistent UUID; no arbitrary object ID.
        elif mid in (156,157,158,159):
            slot=read('h')
            if not 0<=slot<135:raise ValueError('Helper bag slot')
            if mid==156:
                material=read('i')
                if not 0<=material<135:raise ValueError('Helper EXP slot')
            elif mid==159:
                other=read('h')
                if not 0<=other<135 or other==slot:raise ValueError('Helper transfer slot')
            elif mid==158:
                count=read('H')
                if count>3:raise ValueError('Helper material count')
                for _ in range(count):
                    material=read('h')
                    if not 0<=material<135:raise ValueError('Helper material slot')
        elif mid in (304,558):
            from bangbang.gameplay.modes.pve.pve_catalog import REQUEST_MAPS
            if read('I') not in REQUEST_MAPS:raise ValueError('Unsupported solo PvE map')
        elif mid in (200, 203):
            string()
        elif mid == 204:
            string()
            if read('I') != 0:
                raise ValueError('M8 strengthen material mode')
        elif mid == 207:
            string(); string(empty=True)
            if read('B') != 0:
                raise ValueError('M8 owned tank container')
        elif mid == 210:
            string(); read('I')
        elif mid == 153:
            container, slot = read('Ih')
            target = string(empty=True)
            count, auto = read('iB')
            # M8 sends the native self-target sentinel, never another UUID.
            if container not in (4, 7) or slot < (-1 if container == 7 else 0) or target or count != 1 or auto:
                raise ValueError('M8 self cosmetic request')
        elif mid == 250:
            kind, goods, coin, price, count, entries = read('iIIiiH')
            # Only the exact silver Guild donation can exceed the historical
            # shop count. Its 5M units cost 500M silver and yield 50M points;
            # all other purchases retain the existing 1000-unit bridge guard.
            limit = 5_000_000 if (kind, goods, coin, price) == (8, 408000002, 2, 100) else 1000
            if kind not in (1, 8) or not goods or coin not in (1, 2) or price < 0 or not 1 <= count <= limit or not 1 <= entries <= 6:
                raise ValueError('M8 supported purchase shape')
            seen = set()
            for _ in range(entries):
                currency, amount = read('Ii')
                if currency not in range(1, 7) or currency in seen or amount < 0:
                    raise ValueError('M8 coin vector')
                seen.add(currency)
        elif mid == 79:
            read('I')
        elif mid == 88:
            options = json.loads(string(16384))
            if not isinstance(options, dict) or any(key in options and not isinstance(options[key], list)
                                                    for key in ('skillSlot', 'keyBoardSet')):
                raise ValueError('M8 native character options')
        elif mid in (423, 652, 657, 660, 666):
            pass
        elif mid == 424:
            board()
            for _ in range(30):
                read('I')
        elif mid == 425:
            board(); name = string(128, empty=True)
            if len(name) > 32 or any(ord(c) < 32 for c in name):
                raise ValueError('M8 crystal board name')
        elif mid == 427:
            board(); string()
        elif mid == 426:
            kind, count = read('IH')
            if kind != 1 or not 1 <= count <= 1000:
                raise ValueError('M8 crystal sale vector')
            for _ in range(count):
                read('I')
        elif mid == 430:
            if read('I') not in (3, 4, 5, 6):
                raise ValueError('M8 crystal pack')
        elif mid == 155:
            count = read('H')
            if not 1 <= count <= 100:
                raise ValueError('M8 crystal recipe vector')
            for _ in range(count):
                _, amount = read('II')
                if not 1 <= amount <= 999:
                    raise ValueError('M8 crystal exchange amount')
            if read('H') != 0:
                raise ValueError('M8 crystal exchange uses fragments')
        elif mid == 75:
            name = string(96)
            if not name.strip() or read('i') != 0:
                raise ValueError('M813 character rename')
        elif mid in (68, 69, 76, 77):
            for _ in range(2 if mid == 69 else 1):
                name = string(12)
                if not name.strip() or any(ord(c) < 32 for c in name):
                    raise ValueError('M8 Guild/team name')
            if mid == 76 and not read('I'):
                raise ValueError('M8 Guild team')
        elif mid == 651:
            if not all(read('II')):
                raise ValueError('M8 Guild invitation')
        elif mid in (653, 654):
            string()
            if mid == 654 and read('i') not in (0, 5, 9, 10):
                raise ValueError('M8 Guild office')
            if not read('I'):
                raise ValueError('M8 Guild team')
        elif mid == 655:
            kind, value = read('ii')
            if not (kind == 1 and 0 <= value <= 7 or kind == 2 and 1 <= value <= 100 or kind == 3 and 0 <= value <= 100000):
                raise ValueError('M8 Guild recruitment setting')
        elif mid == 665:
            if not read('I'):
                raise ValueError('M8 Guild team')
        elif mid == 668:
            if not read('I'):
                raise ValueError('M8 origin team')
            string()
            if not read('I'):
                raise ValueError('M8 destination team')
            string(empty=True)
        elif mid in (669, 670):
            if not read('I'):
                raise ValueError('M8 Guild team')
            string()
        elif mid == 778:
            string()
            if not read('I'):
                raise ValueError('M8 Guild team')
        elif mid == 656:
            guild = read('I'); inviter = string(empty=True); fast = read('B')
            if not guild or inviter or fast not in (0, 1):
                raise ValueError('M8 direct Guild application')
        elif mid in (320, 672):
            if not read('I'):
                raise ValueError('M8 Guild skill group')
        elif mid in (321, 322):
            if read('I') not in (1, 5, 6, 7, 8):
                raise ValueError('M8 Guild skill slot')
            if mid == 322:
                read('II')
        elif mid in (662, 663):
            string(1000, empty=True)
        elif mid == 658:
            string()
            if not read('I'):
                raise ValueError('M8 Guild team')
        elif mid == 659:
            string()
        else:
            raise ValueError('Unreviewed M8 request')
        if pos != len(body):
            raise ValueError('M8 payload length')


def handle_websocket(handler, *, session, store):
    """Upgrade one authenticated request and relay to the fixed local TCP server."""
    if not session or not session.get("username") or not session.get("cookie"):
        handler.send_error(HTTPStatus.UNAUTHORIZED, "Login required")
        return
    if not _same_origin(handler):
        handler.send_error(HTTPStatus.FORBIDDEN, "Same-origin page required")
        return
    try:
        role = _requested_role(handler.path)
    except ValueError:
        handler.send_error(HTTPStatus.BAD_REQUEST, "Invalid HTML5 connection role")
        return
    if parse_qs(urlsplit(handler.path).query).get("build") != [client_build.current()]:
        handler.send_error(HTTPStatus.UPGRADE_REQUIRED, "Outdated game client")
        return
    if (handler.headers.get("Upgrade", "").lower() != "websocket"
            or "upgrade" not in {s.strip().lower() for s in handler.headers.get("Connection", "").split(",")}
            or handler.headers.get("Sec-WebSocket-Version") != "13"):
        handler.send_error(HTTPStatus.BAD_REQUEST, "WebSocket v13 upgrade required")
        return
    try:
        key = handler.headers.get("Sec-WebSocket-Key", "")
        if len(base64.b64decode(key, validate=True)) != 16:
            raise ValueError("Bad key")
    except (ValueError, base64.binascii.Error):
        handler.send_error(HTTPStatus.BAD_REQUEST, "Invalid websocket key")
        return
    lease = SessionLease(session, store)
    try:
        active = lease.active(force=True)
    except Exception:
        handler.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "Session service unavailable")
        return
    if not active:
        handler.send_error(HTTPStatus.UNAUTHORIZED, "Login required")
        return
    try:
        from bangbang.services import server_telemetry
        maint = server_telemetry.get_maintenance(path=getattr(store, "path", None))
        if maint.get("enabled") and not (maint.get("allow_admin") and session["username"] == "admin"):
            handler.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "Server under maintenance")
            return
    except Exception:
        pass
    username = session['username']
    with _active_lock:
        count = _reservations.get(username, 0)
        reserved = count < MAX_ACCOUNT_CONNECTIONS and sum(_reservations.values()) < MAX_CONNECTIONS
        if reserved:
            _reservations[username] = count + 1
            perf.gauge('ws.reservations', sum(_reservations.values()))
    if not reserved:
        perf.incr('ws.rejected_limit')
        handler.send_error(HTTPStatus.TOO_MANY_REQUESTS, "WebSocket connection limit")
        return
    try:
        _bridge_connection(handler, session, key, lease, role)
    finally:
        with _active_lock:
            if _reservations[username] == 1:
                del _reservations[username]
            else:
                _reservations[username] -= 1
            perf.gauge('ws.reservations', sum(_reservations.values()))


def _bridge_connection(handler, session, key, lease, role):
    try:
        native = socket.create_connection(TCP_DESTINATION, timeout=3)
        native.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        native.settimeout(min(1.0, SESSION_CHECK_INTERVAL))
    except OSError:
        handler.send_error(HTTPStatus.BAD_GATEWAY, "Native TCP service unavailable")
        return

    accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
    previous = handler.protocol_version
    handler.protocol_version = "HTTP/1.1"
    try:
        handler.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        handler.send_header("Upgrade", "websocket")
        handler.send_header("Connection", "Upgrade")
        handler.send_header("Sec-WebSocket-Accept", accept)
        handler.end_headers()
    except OSError:
        native.close()
        return
    finally:
        handler.protocol_version = previous
    handler.close_connection = True
    handler.connection.settimeout(CLIENT_IDLE_TIMEOUT)
    write_lock = threading.Lock()
    closed = threading.Event()
    close_sent = False
    guard = NativeGuard(role, lease)

    def send_ws(data, opcode=2):
        nonlocal close_sent
        with write_lock:
            if close_sent:
                return
            if opcode == 8:
                close_sent = True
            started = time.perf_counter()
            handler.wfile.write(_pack_ws(data, opcode))
            handler.wfile.flush()
            elapsed = (time.perf_counter() - started) * 1000
            perf.observe('ws.send_ms', elapsed)
            perf.incr('ws.bytes_out', len(data) + 2)
            perf.incr('ws.messages_out')
            if elapsed >= 50.0:
                perf.incr('ws.slow_sends')

    def send_close(code, reason):
        try:
            send_ws(struct.pack("!H", code) + reason.encode("utf-8")[:100], 8)
        except OSError:
            pass

    def stop_browser():
        try:
            handler.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    motion = MotionRelay(native, stop_browser) if role == 'GATE' and BATTLE_QUIC else None
    next_offer = 0.0
    ws_entry = (handler.connection, stop_browser, session['cookie'])
    with _active_lock:
        _active_sockets.setdefault(session["username"], set()).add(ws_entry)
        perf.gauge('ws.connections', sum(len(v) for v in _active_sockets.values()))

    def from_native():
        next_check = time.monotonic() + SESSION_CHECK_INTERVAL
        code, reason = 1011, "Native connection closed"
        try:
            while not closed.is_set():
                now = time.monotonic()
                if now >= next_check:
                    if not lease.active(force=True):
                        code, reason = 1008, "Web session expired"
                        break
                    next_check = now + SESSION_CHECK_INTERVAL
                try:
                    data = native.recv(16384)
                except socket.timeout:
                    continue
                if not data:
                    break
                send_ws(data)
        except (OSError, EOFError):
            pass
        except Exception:
            code, reason = 1011, "Session service unavailable"
        finally:
            if not closed.is_set():
                send_close(code, reason)
                closed.set()
                stop_browser()

    thread = threading.Thread(target=from_native, name="bb-html5-" + role.lower(), daemon=True)
    thread.start()
    fragment = None
    frame_budget = 180.0
    budget_at = time.monotonic()
    try:
        while not closed.is_set():
            final, opcode, payload = _read_ws(handler.rfile)
            now = time.monotonic()
            frame_budget = min(180.0, frame_budget + (now - budget_at) * 120) - 1
            budget_at = now
            if frame_budget < 0:
                raise WebSocketError("WebSocket frame rate exceeded", 1008)
            if opcode == 8:
                _validate_close(payload)
                send_ws(payload, 8)
                break
            if opcode == 9:
                send_ws(payload, 10)
                continue
            if opcode == 10:
                continue
            if opcode == 1:
                if (motion and fragment is None and final and guard.sync_sent and lease.active()):
                    if payload in (b'bb-motion/1', b'bb-motion/1 opt-in'):
                        if (now >= next_offer and motion.order.scene
                                and (not BATTLE_QUIC.opt_in or payload.endswith(b'opt-in'))):
                            next_offer = now + 5
                            offer = BATTLE_QUIC.offer(motion)
                            if offer:
                                send_ws(json.dumps({'type': 'battle-motion', **offer}).encode(), 1)
                        continue
                    if payload == b'bb-motion/1 ready':
                        if motion.activate():
                            send_ws(b'{"type":"battle-motion-ready"}', 1)
                        continue
                raise WebSocketError("Binary messages required", 1003)
            if opcode == 2:
                if fragment is not None:
                    raise WebSocketError("Continuation frame expected")
                if not final:
                    fragment = bytearray(payload)
                    continue
            elif opcode == 0:
                if fragment is None:
                    raise WebSocketError("Unexpected continuation frame")
                fragment.extend(payload)
                if len(fragment) > MAX_FRAME:
                    raise WebSocketError("WebSocket message too large", 1009)
                if not final:
                    continue
                payload, fragment = bytes(fragment), None
            if not lease.active():
                raise WebSocketError("Web session expired", 1008)
            feed_started = time.perf_counter()
            frames = guard.feed(payload)
            perf.observe('ws.feed_ms', (time.perf_counter() - feed_started) * 1000)
            perf.incr('ws.bytes_in', len(payload))
            perf.incr('ws.messages_in', len(frames))
            if motion and frames:
                motion.send_reliable(frames)
            else:
                for frame in frames:
                    native.sendall(frame)
    except WebSocketError as exc:
        send_close(exc.code, str(exc))
    except socket.timeout:
        send_close(1001, "Connection idle timeout")
    except (EOFError, OSError):
        pass
    except Exception:
        send_close(1011, "Session service unavailable")
    finally:
        closed.set()
        if motion:
            motion.close()
        with _active_lock:
            bucket = _active_sockets.get(session["username"])
            if bucket is not None:
                bucket.discard(ws_entry)
                if not bucket:
                    _active_sockets.pop(session["username"], None)
            perf.gauge('ws.connections', sum(len(v) for v in _active_sockets.values()))
        try:
            native.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        native.close()
        thread.join(timeout=2)
