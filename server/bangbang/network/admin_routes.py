"""Explicitly enabled, same-origin loopback-only offline gift-mail admin API.

There is no anonymous grant route, URL secret, direct inventory grant or CORS.
The random operator key is created outside www only by --enable-admin-buff.
Successful HTTP sends enqueue durable mail; a game GATE claim delivers it.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import posixpath
import re
import secrets
import ssl
import stat
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit

from bangbang.application.paths import ADMIN_KEY
from bangbang.network import admin_operations
from bangbang.network.admin_operations import AdminError, PREFIX
from bangbang.persistence import storage
from bangbang.services import game_server_controller
from bangbang.services import mail_service as offline_mail

COOKIE = 'bb_admin_session'


def _cookie_name() -> str:
    return f"{game_server_controller.cookie_prefix()}admin_session"
MAX_BODY = 65536
SESSION_SECONDS = 1800
PREVIEW_SECONDS = 300
_TOKEN = re.compile(r'^[0-9a-f]{64}$')
_access = None
_access_key_path: Path | None = None
_access_lock = threading.Lock()


class Access:
    def __init__(self, secret):
        if not isinstance(secret, str) or not _TOKEN.fullmatch(secret):
            raise ValueError('Admin key must be a random 256-bit hex key')
        self.secret_hash = hashlib.sha256(secret.encode('ascii')).digest()
        self.sessions = {}
        self.failures = []
        self.lock = threading.RLock()

    def unlock(self, secret):
        now = time.time()
        with self.lock:
            self.failures = [stamp for stamp in self.failures if now - stamp < 60]
            if len(self.failures) >= 5:
                raise AdminError(429, 'rate_limited', 'Đã nhập sai nhiều lần. Chờ một phút rồi thử lại.')
            valid = isinstance(secret, str) and _TOKEN.fullmatch(secret)
            hashed = hashlib.sha256(secret.encode('ascii')).digest() if valid else b''
            if not valid or not secrets.compare_digest(hashed, self.secret_hash):
                self.failures.append(now)
                raise AdminError(401, 'unlock_failed', 'Khóa quản trị không đúng.')
            self._prune(now)
            if len(self.sessions) >= 8:
                raise AdminError(429, 'session_limit', 'Đã mở đủ 8 phiên quản trị. Đăng xuất phiên cũ hoặc chờ hết hạn.')
            token = secrets.token_hex(32)
            entry = dict(csrf=secrets.token_hex(32), expires_at=int(now) + SESSION_SECONDS,
                         previews={}, session_id=secrets.token_hex(16))
            self.sessions[hashlib.sha256(token.encode('ascii')).digest()] = entry
            self.failures.clear()
            return token, entry

    def _prune(self, now):
        for key in list(self.sessions):
            if self.sessions[key]['expires_at'] <= now:
                del self.sessions[key]

    def session(self, token):
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            return None
        with self.lock:
            self._prune(time.time())
            return self.sessions.get(hashlib.sha256(token.encode('ascii')).digest())

    def logout(self, token):
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            return
        with self.lock:
            self.sessions.pop(hashlib.sha256(token.encode('ascii')).digest(), None)

    def prove(self, session, payload_hash):
        now = int(time.time())
        with self.lock:
            proofs = session['previews']
            for token in list(proofs):
                if proofs[token]['expires_at'] <= now:
                    del proofs[token]
            if len(proofs) >= 32:
                proofs.pop(next(iter(proofs)))
            token = secrets.token_hex(32)
            proofs[token] = dict(payload_hash=payload_hash, expires_at=now + PREVIEW_SECONDS)
            return token, now + PREVIEW_SECONDS

    def check_proof(self, session, token, payload_hash):
        proof = self.preview_proof(session, token)
        return bool(proof and secrets.compare_digest(proof['payload_hash'], payload_hash))

    def preview_proof(self, session, token):
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            return None
        with self.lock:
            proof = session['previews'].get(token)
            return proof.copy() if proof and proof['expires_at'] > time.time() else None


def _safe_key_path(path):
    path = Path(path).absolute()
    # A key in any served directory is forbidden, including paths containing ..
    # or symlinks that would otherwise disguise the resolved location.
    if '..' in path.parts:
        raise ValueError('Admin key path must not contain parent traversal')
    for forbidden in (storage.ROOT / 'client', storage.ROOT / 'assets', storage.ROOT / 'www'):
        served = forbidden.resolve()
        if path == served or served in path.parents:
            raise ValueError('Admin key must be outside served web/asset directories')
    for part in [*reversed(path.parents), path]:
        try:
            record = part.lstat()
        except FileNotFoundError:
            if part == path:
                break
            raise ValueError('Admin key parent must already exist')
        if stat.S_ISLNK(record.st_mode) or getattr(record, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Admin key path must not contain symlinks/reparse points')
    return path


def _replace_key(path: Path) -> None:
    # Stage the complete key in a private directory on the same volume.
    with tempfile.TemporaryDirectory(prefix='.admin-key-', dir=path.parent) as directory:
        candidate = Path(directory) / path.name
        with os.fdopen(os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
            stream.write(secrets.token_hex(32).encode('ascii') + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == 'nt':
            # Keep the private ACL when the file moves into the shared data directory.
            icacls = Path(os.environ['SystemRoot']) / 'System32' / 'icacls.exe'
            try:
                subprocess.run([str(icacls), str(candidate), '/inheritance:d'], check=True,
                               capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            except (OSError, subprocess.SubprocessError) as exc:
                raise RuntimeError('Không đặt được quyền riêng tư cho tệp khóa quản trị.') from exc
        os.replace(candidate, path)


def _read_key(path: Path) -> str:
    _safe_key_path(path)
    flags = (os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) |
             getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        record = os.fstat(stream.fileno())
        # Recheck both ancestry and final identity after opening. An attacker
        # replacing a name while it is being checked must never make us read a
        # different key through an unchecked symlink/reparse point.
        checked = _safe_key_path(path).lstat()
        if (record.st_dev, record.st_ino) != (checked.st_dev, checked.st_ino):
            raise ValueError('Admin key changed while opening')
        if not stat.S_ISREG(record.st_mode) or record.st_nlink != 1 or record.st_size > 128:
            raise ValueError('Admin key must be a small private regular file')
        if os.name != 'nt' and (record.st_mode & 0o077 or record.st_uid != os.getuid()):
            raise ValueError('Admin key must be owned by this account and chmod 600')
        return stream.read(129).strip().decode('ascii')


def enable(key_path=None, *, initialize_database=True, rotate=False):
    """Only called by the explicit CLI flag. Never print or log key contents."""
    global _access, _access_key_path
    path = _safe_key_path(key_path or ADMIN_KEY)
    if rotate:
        _replace_key(path)
    try:
        secret = _read_key(path)
    except FileNotFoundError:
        value = secrets.token_hex(32).encode('ascii') + b'\n'
        create = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        try:
            with os.fdopen(os.open(path, create, 0o600), 'wb') as stream:
                stream.write(value)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            pass  # Another launcher created the shared key first.
        secret = _read_key(path)
    access = Access(secret)
    if initialize_database:
        from bangbang.services import access_keys, admin_accounts
        admin_accounts.initialize()
        access_keys.initialize()
    with _access_lock:
        _access, _access_key_path = access, path
    return path


def _current_access():
    global _access
    with _access_lock:
        if _access_key_path is None:
            return None
        try:
            secret = _read_key(_access_key_path)
            digest = hashlib.sha256(secret.encode('ascii')).digest()
            if _access is None or not secrets.compare_digest(digest, _access.secret_hash):
                _access = Access(secret)
            return _access
        except (OSError, ValueError) as exc:
            _access = None
            raise AdminError(503, 'admin_key_unavailable', 'Không đọc được tệp khóa quản trị. Kiểm tra đường dẫn đã in khi mở bảng.') from exc


def enabled():
    return _access_key_path is not None


def page_path(path):
    # Match SimpleHTTPRequestHandler's decoded/normalised served path too, so
    # percent-encoding or dot segments cannot bypass the local-only page guard.
    try:
        decoded = unquote(path, errors='surrogatepass')
    except UnicodeDecodeError:
        decoded = unquote(path)
    normalized = posixpath.normpath(decoded)
    return normalized == '/admin/buff' or normalized.startswith('/admin/buff/')


def _single(handler, name, required=False):
    values = handler.headers.get_all(name, [])
    if len(values) > 1 or required and not values:
        raise AdminError(400, 'header_invalid', 'Header quản trị không hợp lệ.')
    return values[0] if values else None


def guard(handler, *, mutation=False):
    """Check actual peer + exact loopback authority, never X-Forwarded-*.

    Host protects against DNS rebinding. All mutations require an exact Origin
    and JSON; an authenticated cookie also needs the separate CSRF header.
    """
    try:
        peer = ipaddress.ip_address(handler.client_address[0])
    except ValueError as exc:
        raise AdminError(403, 'local_only', 'Web quản trị chỉ mở trên máy chạy server.') from exc
    if not peer.is_loopback:
        raise AdminError(403, 'local_only', 'Web quản trị chỉ mở trên máy chạy server.')
    host = _single(handler, 'Host', True)
    port = int(handler.server.server_address[1])
    loopback_hosts = ('127.0.0.1', 'localhost', '[::1]')
    allowed = {f'{name}:{port}' for name in loopback_hosts}
    secure = isinstance(handler.connection, ssl.SSLSocket)
    if port == (443 if secure else 80):
        allowed.update(loopback_hosts)
    if host not in allowed:
        raise AdminError(403, 'host_invalid', 'Dùng đúng địa chỉ localhost hoặc 127.0.0.1 và cổng server.')
    origin = _single(handler, 'Origin', mutation)
    expected = ('https://' if secure else 'http://') + host
    if origin is not None and origin != expected:
        raise AdminError(403, 'origin_invalid', 'Nguồn yêu cầu không khớp trang quản trị.')
    fetch_site = _single(handler, 'Sec-Fetch-Site')
    if fetch_site is not None and fetch_site not in ('none', 'same-origin'):
        raise AdminError(403, 'origin_invalid', 'Không cho phép website khác gọi quản trị local.')
    if _single(handler, 'Transfer-Encoding') is not None:
        raise AdminError(400, 'body_invalid', 'Không hỗ trợ Transfer-Encoding cho quản trị.')
    if mutation:
        ctype = _single(handler, 'Content-Type', True)
        if ctype.lower() not in ('application/json', 'application/json; charset=utf-8'):
            raise AdminError(415, 'content_type', 'Yêu cầu quản trị phải dùng JSON.')


def _cookie(handler):
    raw = _single(handler, 'Cookie') or ''
    if len(raw) > 8192:
        raise AdminError(400, 'cookie_invalid', 'Cookie quá dài.')
    cookie_name = _cookie_name()
    found = []
    for part in raw.split(';'):
        key, sep, value = part.strip().partition('=')
        if sep and key == cookie_name:
            found.append(value)
    if len(found) > 1:
        raise AdminError(400, 'cookie_invalid', 'Cookie quản trị bị lặp.')
    return found[0] if found else None


def _json_body(handler):
    value = _single(handler, 'Content-Length', True)
    if not value.isdecimal() or not 2 <= int(value) <= MAX_BODY:
        raise AdminError(413, 'body_limit', 'Nội dung yêu cầu vượt giới hạn quản trị.')
    previous_timeout = handler.connection.gettimeout()
    try:
        handler.connection.settimeout(10)
        raw = handler.rfile.read(int(value))
        handler._body_drained = True
    except TimeoutError as exc:
        raise AdminError(408, 'body_timeout', 'Yêu cầu quản trị gửi quá chậm; chưa thực hiện thao tác.') from exc
    finally:
        handler.connection.settimeout(previous_timeout)
    if len(raw) != int(value):
        raise AdminError(400, 'body_invalid', 'Nội dung yêu cầu chưa đầy đủ.')
    def pairs(values):
        result = {}
        for key, item in values:
            if key in result:
                raise ValueError('Duplicate JSON key')
            result[key] = item
        return result
    try:
        body = json.loads(raw.decode('utf-8'), object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))
    except (UnicodeError, ValueError) as exc:
        raise AdminError(400, 'json_invalid', 'JSON không hợp lệ.') from exc
    if not isinstance(body, dict):
        raise AdminError(400, 'json_invalid', 'Nội dung JSON phải là object.')
    return body


def _send(handler, status, value, *, cookie=None, clear=False):
    raw = offline_mail.json_text(value).encode('utf-8')
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Referrer-Policy', 'no-referrer')
    handler.send_header('X-Frame-Options', 'DENY')
    handler.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'")
    handler.send_header('Content-Length', str(len(raw)))
    if cookie is not None or clear:
        suffix = '; Secure' if isinstance(handler.connection, ssl.SSLSocket) else ''
        handler.send_header('Set-Cookie', _cookie_name() + '=' + (cookie or '') +
                            '; Path=/api/admin/; HttpOnly; SameSite=Strict; Max-Age=' +
                            ('0' if clear else str(SESSION_SECONDS)) + suffix)
    if handler.command == 'POST' and status >= 400 and not getattr(handler, '_body_drained', False):
        handler.close_connection = True
        handler.send_header('Connection', 'close')
    handler.end_headers()
    if handler.command != 'HEAD':
        handler.wfile.write(raw)


def protect_page(handler):
    try:
        guard(handler)
        return True
    except AdminError as exc:
        _send(handler, exc.status, dict(ok=False, error=exc.envelope()))
        return False


def handle(handler):
    """Called only for /api/admin/*. Return one JSON response, never fallthrough."""
    try:
        mutation = handler.command == 'POST'
        guard(handler, mutation=mutation)
        if handler.command not in ('GET', 'POST'):
            raise AdminError(405, 'method_invalid', 'Phương thức không được hỗ trợ.')
        parsed = urlsplit(handler.path)
        path = parsed.path
        if mutation and parsed.query:
            raise AdminError(400, 'query_invalid', 'Không truyền dữ liệu quản trị trong URL.')
        access = _current_access()
        if access is None:
            if path == PREFIX + 'session' and not mutation:
                return _send(handler, 200, dict(ok=True, enabled=False, authenticated=False, version='m29'))
            raise AdminError(503, 'admin_disabled', 'Dừng server rồi mở bằng --enable-admin-buff để bật quản trị local.')
        token = _cookie(handler)
        session = access.session(token)
        if path == PREFIX + 'session':
            if mutation:
                body = _json_body(handler)
                if set(body) != {'secret'}:
                    raise AdminError(400, 'payload_invalid', 'Nhập khóa quản trị local.')
                new_token, session = access.unlock(body['secret'])
                if token:
                    access.logout(token)
                return _send(handler, 200, dict(ok=True, enabled=True, authenticated=True, version='m29',
                                               csrf=session['csrf'], expires_at=session['expires_at']), cookie=new_token)
            if parsed.query:
                raise AdminError(400, 'query_invalid', 'Trạng thái quản trị không nhận tham số URL.')
            return _send(handler, 200, dict(ok=True, enabled=True, authenticated=session is not None, version='m29',
                                           **(dict(csrf=session['csrf'], expires_at=session['expires_at']) if session else {})))
        if session is None:
            raise AdminError(401, 'admin_required', 'Mở khóa quản trị trước khi tiếp tục.')
        body = {}
        if mutation:
            csrf = _single(handler, 'X-CSRF-Token', True)
            if not isinstance(csrf, str) or not _TOKEN.fullmatch(csrf) or not secrets.compare_digest(csrf, session['csrf']):
                raise AdminError(403, 'csrf_invalid', 'Phiên xác nhận đã đổi; tải lại trang quản trị.')
            body = _json_body(handler)
        if path == PREFIX + 'logout' and mutation:
            if body:
                raise AdminError(400, 'payload_invalid', 'Yêu cầu đăng xuất không hợp lệ.')
            access.logout(token)
            return _send(handler, 200, dict(ok=True, authenticated=False), clear=True)
        if path == PREFIX + 'logging':
            from bangbang.application import logging_config as server_logging
            if parsed.query:
                raise AdminError(400, 'query_invalid', 'Log không nhận tham số URL.')
            if mutation:
                if set(body) != {'enabled'} or type(body['enabled']) is not bool:
                    raise AdminError(400, 'payload_invalid', 'Chọn bật hoặc tắt ghi log.')
                try:
                    result = server_logging.set_file_logging(body['enabled'])
                except OSError:
                    raise AdminError(500, 'log_unavailable', 'Không mở được file log. Kiểm tra quyền ghi thư mục game.')
            else:
                result = server_logging.status()
            return _send(handler, 200, dict(ok=True, **result))
        remote = getattr(handler.server, 'admin_backend', None)
        if remote is None:
            status, result = admin_operations.perform(handler.command, handler.path, body, access, session)
        else:
            status, result = remote(handler.command, handler.path, body, access, session)
            if path == PREFIX + 'overview' and result.get('ok'):
                from bangbang.application import logging_config as server_logging
                result['logging'] = server_logging.status()
        return _send(handler, status, result)
    except Exception as exc:
        status, result = admin_operations.error_result(exc, handler.command, handler.path)
        return _send(handler, status, result)
