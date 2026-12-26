"""Account enrollment, credential upgrades, and single-use email actions."""
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
import hashlib
import json
import logging
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
import unicodedata
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from bangbang.persistence.storage import connection, table_exists
from bangbang.services import access_keys
from bangbang.services.account_lifecycle import account_lock, block_reason

_HASHER = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
_PASSWORD_SLOTS = threading.BoundedSemaphore(3)
_MAIL = ThreadPoolExecutor(max_workers=2, thread_name_prefix='bb-account-email')
_MAIL_SLOTS = threading.BoundedSemaphore(32)
_EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,63}", re.ASCII)
_TOKEN = re.compile(r'[a-zA-Z0-9_-]{43}', re.ASCII)
_GENERIC = 'Nếu yêu cầu hợp lệ, hãy kiểm tra hộp thư để tiếp tục.'
_PASSWORD_SIGNUP = 'Nếu tên tài khoản khả dụng, bạn có thể đăng nhập bằng mật khẩu vừa đặt.'
_BAD_TOKEN = 'Liên kết đã hết hạn hoặc không còn hiệu lực.'
_BAD_LOGIN = 'Thông tin đăng nhập hoặc mã truy cập không hợp lệ.'
_BAD_PASSWORD_LOGIN = 'Tên tài khoản hoặc mật khẩu không hợp lệ.'
_BAD_LEGACY_KEY = 'Không thể dùng mã này để khôi phục tài khoản.'
_MAIL_UNAVAILABLE = 'Dịch vụ email đang gián đoạn. Vui lòng thử lại sau.'


def normalize_username(value):
    return unicodedata.normalize('NFKC', value).strip().casefold()


def normalize_email(value):
    value = unicodedata.normalize('NFKC', value).strip().casefold()
    if len(value) <= 254 and _EMAIL.fullmatch(value):
        local, domain = value.split('@')
        if len(local) <= 64 and all(part and not part.startswith('-') and not part.endswith('-')
                                   for part in domain.split('.')) and not (
                                   local.startswith('.') or local.endswith('.') or '..' in local):
            return value
    return ''


def _player_name(value):
    text = unicodedata.normalize('NFKC', value)
    if not all(c.isalnum() or c in ' _-.' for c in text):
        return ''
    text = ' '.join(text.split())
    if not 3 <= len(text) <= 16 or not any(c.isalnum() for c in text):
        return ''
    return text


def _name_key(value):
    return ' '.join(normalize_username(value).split())


class _NameTaken(Exception):
    """Abort the entire registration, including any access-key binding."""


def _ensure_player_names(db):
    db.execute('CREATE TABLE IF NOT EXISTS player_names_v1 ('
               'username TEXT PRIMARY KEY REFERENCES users(username) ON DELETE CASCADE,'
               'display_name TEXT NOT NULL,name_key TEXT UNIQUE NOT NULL)')
    # Reserve actual legacy character names before usernames without a character.
    # Never rewrite a saved world, including old names that collide after normalization.
    existing = table_exists(db, 'characters') and table_exists(db, 'worlds')
    query = ('SELECT u.username, w.state FROM users u '
             'LEFT JOIN characters c ON c.username=u.username '
             'LEFT JOIN worlds w ON w.profile_id=c.profile_id ' if existing else
             'SELECT u.username, NULL FROM users u ')
    query += ('LEFT JOIN player_names_v1 n ON n.username=u.username WHERE n.username IS NULL '
              + ('ORDER BY w.state IS NULL, u.username' if existing else 'ORDER BY u.username'))
    for username, raw in db.execute(query).fetchall():
        name = (json.loads(raw).get('name') if raw else None) or username
        db.execute('INSERT INTO player_names_v1(username,display_name,name_key) VALUES (?,?,?) '
                   'ON CONFLICT DO NOTHING', (username, name, _name_key(name)))


def ensure_schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS account_auth_v1 ('
               'username TEXT PRIMARY KEY REFERENCES users(username) ON DELETE CASCADE,'
               'username_norm TEXT UNIQUE NOT NULL,email_norm TEXT UNIQUE,verified_at INTEGER,'
               'password_required INTEGER NOT NULL DEFAULT 0 CHECK(password_required IN (0,1)),'
               'enrollment_pending INTEGER NOT NULL DEFAULT 0 CHECK(enrollment_pending IN (0,1)),'
               'CHECK(verified_at IS NULL OR email_norm IS NOT NULL))')
    db.execute('CREATE TABLE IF NOT EXISTS account_tokens_v1 ('
               'digest TEXT PRIMARY KEY,username TEXT NOT NULL REFERENCES account_auth_v1(username) ON DELETE CASCADE,'
               "purpose TEXT NOT NULL CHECK(purpose IN ('verify','reset')), email_norm TEXT NOT NULL,"
               'expires_at INTEGER NOT NULL, UNIQUE(username,purpose))')
    _ensure_player_names(db)
    missing = db.execute('SELECT u.username FROM users u LEFT JOIN account_auth_v1 a '
                         'ON a.username=u.username WHERE a.username IS NULL').fetchall()
    reserved = {row[0] for row in db.execute('SELECT username_norm FROM account_auth_v1')}
    for row in missing:
        normalized = normalize_username(row[0])
        if normalized in reserved:
            raise RuntimeError('Tên tài khoản cũ trùng nhau sau chuẩn hóa. Cần xử lý trước khi di trú.')
        reserved.add(normalized)
        db.execute('INSERT INTO account_auth_v1(username,username_norm) VALUES (?,?)', (row[0], normalized))


def _smtp_settings():
    base = os.environ.get('BB_AUTH_LINK_BASE', '')
    parsed = urlsplit(base)
    public_origin = os.environ.get('BB_PUBLIC_GAME_ORIGIN', '').rstrip('/')
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or
            parsed.query or parsed.fragment or not parsed.path.endswith('/html5/account.html') or
            (public_origin and f'{parsed.scheme}://{parsed.netloc}' != public_origin)):
        return None
    host = os.environ.get('BB_SMTP_HOST')
    sender = normalize_email(os.environ.get('BB_SMTP_FROM', ''))
    mode = os.environ.get('BB_SMTP_TLS', 'starttls')
    if not host or not sender or (mode not in ('starttls', 'ssl') and not
                                  (mode == 'mock' and host in ('127.0.0.1', '::1'))):
        return None
    try:
        port = int(os.environ.get('BB_SMTP_PORT', '465' if mode == 'ssl' else '587'))
    except ValueError:
        return None
    if not 1 <= port <= 65535:
        return None
    return base, host, sender, mode, port


def _send(email, purpose, token):
    try:
        settings = _smtp_settings()
        if settings is None:
            return
        base, host, sender, mode, port = settings
        message = EmailMessage()
        message['From'], message['To'] = sender, email
        message['Subject'] = 'Xác minh email Bang Bang VIE' if purpose == 'verify' else 'Đặt lại mật khẩu Bang Bang VIE'
        message.set_content(f'Mở liên kết để xác nhận yêu cầu.\n\n{base}#{purpose}={token}\n\n'
                            'Nếu bạn không gửi yêu cầu này, hãy bỏ qua email.')
        context = ssl.create_default_context()
        client = (smtplib.SMTP_SSL(host, port, timeout=5, context=context) if mode == 'ssl'
                  else smtplib.SMTP(host, port, timeout=5))
        with client:
            if mode == 'starttls':
                client.starttls(context=context)
            smtp_user = os.environ.get('BB_SMTP_USER')
            if smtp_user:
                client.login(smtp_user, os.environ.get('BB_SMTP_PASSWORD', ''))
            client.send_message(message)
    except (OSError, ValueError):
        logging.getLogger(__name__).warning('Không gửi được email tài khoản qua SMTP.')
    finally:
        _MAIL_SLOTS.release()


def queue_mail(email, purpose, token):
    if _MAIL_SLOTS.acquire(blocking=False):
        _MAIL.submit(_send, email, purpose, token)


def _value(data, field):
    value = data.get(field, '')
    if isinstance(value, str) and len(value) <= 512:
        try:
            value.encode('utf-8')
        except UnicodeError:
            return ''
        return value
    return ''


def _password_valid(password):
    return 12 <= len(password) <= 128 and '\0' not in password and bool(password.strip())


def _hash(password):
    with _PASSWORD_SLOTS:
        return _HASHER.hash(password)


def _valid_credential(password, row):
    from bangbang.services.auth_service import _verify_pw
    saved = row['pw']
    if saved.startswith('$argon2id$'):
        try:
            with _PASSWORD_SLOTS:
                return _HASHER.verify(saved, password), _HASHER.check_needs_rehash(saved)
        except (VerificationError, ValueError):
            return False, False
    ok, _ = _verify_pw(password, row)
    return ok, ok


def _record(db, username):
    return db.execute('SELECT u.salt,u.pw,a.username_norm,a.email_norm,a.verified_at,a.password_required,a.enrollment_pending '
                      'FROM users u JOIN account_auth_v1 a ON a.username=u.username WHERE u.username=?',
                      (username,)).fetchone()


def login(store, username, password, key, cookie=None):
    from bangbang.services.auth_service import _maintenance_block
    bad_login = dict(success=False, message=_BAD_LOGIN if store.require_access_key else _BAD_PASSWORD_LOGIN)
    if len(password) > 256 or '\0' in password:
        return bad_login
    with connection(store.path) as db:
        if store.require_access_key:
            bound = access_keys.key_binding_in_tx(db, key)
            if bound is None:
                return bad_login
            if bound and username and normalize_username(bound) != normalize_username(username):
                return bad_login
            candidate = bound
        else:
            candidate = None
        if not candidate:
            row = db.execute('SELECT username FROM account_auth_v1 WHERE username_norm=?',
                             (normalize_username(username),)).fetchone()
            candidate = row[0] if row else None
        original = _record(db, candidate) if candidate else None
    if original is None or original['enrollment_pending']:
        return bad_login
    if password:
        valid, replace = _valid_credential(password, original)
        if not valid:
            return bad_login
        upgraded = _hash(password) if replace or not original['password_required'] else None
    else:
        if original['password_required'] or not store.require_access_key:
            return bad_login
        upgraded = None
    with account_lock(candidate, store.path), connection(store.path, write=True) as db:
        if _record(db, candidate) != original or block_reason(db, candidate):
            return bad_login
        maintenance = _maintenance_block(db, candidate)
        if maintenance:
            return dict(success=False, maintenance=True, message=maintenance)
        if store.require_access_key:
            if not access_keys.can_use_key_in_tx(db, candidate, key, is_new_user=False, has_password=bool(password)):
                return bad_login
            if not access_keys.verify_or_bind_in_tx(db, candidate, key, is_new_user=False)[0]:
                return bad_login
        if upgraded:
            _set_password(db, candidate, upgraded, revoke=False)
        replaced = store._replace_devices(db, candidate, cookie)
        token, cookie = store._mint(db, candidate)
    return dict(success=True, username=candidate, loginToken=token, cookie=cookie, replaced=replaced)


def _set_password(db, username, digest, *, revoke=True):
    db.execute('UPDATE users SET salt=?,pw=? WHERE username=?', ('', digest, username))
    db.execute('UPDATE account_auth_v1 SET password_required=1 WHERE username=?', (username,))
    if revoke:
        db.execute('DELETE FROM sessions WHERE username=?', (username,))
        db.execute("DELETE FROM account_tokens_v1 WHERE username=? AND purpose='reset'", (username,))


def _issue(db, username, email, purpose):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute('DELETE FROM account_tokens_v1 WHERE expires_at<=?', (now,))
    db.execute('INSERT INTO account_tokens_v1(digest,username,purpose,email_norm,expires_at) VALUES (?,?,?,?,?) '
               'ON CONFLICT(username,purpose) DO UPDATE SET digest=excluded.digest,email_norm=excluded.email_norm,'
               'expires_at=excluded.expires_at',
               (hashlib.sha256(token.encode()).hexdigest(), username, purpose, email,
                now + (86400 if purpose == 'verify' else 1800)))
    return token


def _result(success, message, **fields):
    return dict(success=success, message=message, **fields)


def _recover_legacy(store, data):
    from bangbang.services.auth_service import _maintenance_block
    if store.require_access_key:
        return _result(False, _BAD_LEGACY_KEY)
    password = _value(data, 'password')
    if not _password_valid(password):
        return _result(False, 'Mật khẩu cần từ 12 đến 128 ký tự.')
    key = _value(data, 'accessKey')
    with connection(store.path) as db:
        username = access_keys.lookup_bound_username_in_tx(db, key)
        original = _record(db, username) if username else None
    if original is None or original['password_required'] or original['enrollment_pending']:
        return _result(False, _BAD_LEGACY_KEY)

    digest = _hash(password)
    with account_lock(username, store.path), connection(store.path, write=True) as db:
        if (_record(db, username) != original or block_reason(db, username) or _maintenance_block(db, username)
                or not access_keys.is_key_bound_to_user_in_tx(db, username, key)):
            return _result(False, _BAD_LEGACY_KEY)
        _set_password(db, username, digest)
    return _result(True, 'Đã đặt mật khẩu. Hãy đăng nhập bằng tên tài khoản và mật khẩu mới.',
                   username=username, revoked_username=username)


def _register(store, data):
    from bangbang.services.auth_service import _maintenance_block
    username = unicodedata.normalize('NFKC', _value(data, 'username')).strip()
    email = normalize_email(_value(data, 'email'))
    password = _value(data, 'password')
    key = _value(data, 'accessKey')
    if (not 3 <= len(username) <= 32 or
            any(not (c.isalnum() or c in ' _-.') for c in username)):
        return _result(False, 'Tên tài khoản cần 3–32 ký tự gồm chữ, số, dấu cách hoặc _-.')
    display_name = _player_name(_value(data, 'displayName'))
    if display_name.casefold() == 'admin':
        return _result(False, 'Tên trong game này được dành cho quản trị viên.')
    if not display_name:
        return _result(False, 'Tên trong game cần 3–16 ký tự, có chữ hoặc số. Có thể dùng dấu cách và _ - .')
    if not _password_valid(password):
        return _result(False, 'Mật khẩu cần từ 12 đến 128 ký tự.')
    norm = normalize_username(username)
    if norm == 'admin':
        return _result(False, 'Tên tài khoản này được dành cho quản trị viên.')
    if store.password_signup:
        email = None
    elif not email:
        return _result(False, 'Địa chỉ email không hợp lệ.')
    elif _smtp_settings() is None:
        return _result(False, _MAIL_UNAVAILABLE)
    generic = _PASSWORD_SIGNUP if store.password_signup else _GENERIC
    digest = _hash(password)
    with connection(store.path, write=True) as db:
        if _maintenance_block(db, username) or block_reason(db, username):
            return _result(True, generic)
        if db.execute('SELECT 1 FROM player_names_v1 WHERE name_key=?', (_name_key(display_name),)).fetchone():
            raise _NameTaken()
        if db.execute('SELECT 1 FROM account_auth_v1 WHERE username_norm=? OR email_norm=?', (norm, email)).fetchone():
            return _result(True, generic)
        if store.require_access_key:
            if not access_keys.verify_or_bind_in_tx(db, username, key, is_new_user=True)[0]:
                return _result(True, generic)
        db.execute('INSERT INTO users(username,salt,pw,created) VALUES (?,?,?,?)',
                   (username, '', digest, int(time.time())))
        db.execute('INSERT INTO account_auth_v1(username,username_norm,email_norm,password_required,enrollment_pending) '
                   'VALUES (?,?,?,1,?)',
                   (username, norm, email, int(not store.password_signup)))
        saved = db.execute('INSERT INTO player_names_v1(username,display_name,name_key) VALUES (?,?,?) '
                           'ON CONFLICT(name_key) DO NOTHING', (username, display_name, _name_key(display_name)))
        if saved.rowcount != 1:
            raise _NameTaken()
        if store.password_signup:
            return _result(True, generic)
        token = _issue(db, username, email, 'verify')
    queue_mail(email, 'verify', token)
    return _result(True, _GENERIC)


def request_mail(store, email, purpose, *, username=None):
    if _smtp_settings() is None:
        return False
    with connection(store.path, write=True) as db:
        if username is None:
            row = db.execute('SELECT username,email_norm,verified_at FROM account_auth_v1 WHERE email_norm=?',
                             (email,)).fetchone()
        else:
            row = db.execute('SELECT username,email_norm,verified_at FROM account_auth_v1 WHERE username=?',
                             (username,)).fetchone()
        if not row or not row['email_norm'] or bool(row['verified_at']) != (purpose == 'reset'):
            return False
        if block_reason(db, row['username']):
            return False
        token = _issue(db, row['username'], row['email_norm'], purpose)
    queue_mail(row['email_norm'], purpose, token)
    return True


def _consume(store, data, action):
    raw = _value(data, 'token')
    if not _TOKEN.fullmatch(raw):
        return _result(False, _BAD_TOKEN)
    password = _value(data, 'password')
    if action == 'reset' and not _password_valid(password):
        return _result(False, 'Mật khẩu cần từ 12 đến 128 ký tự.')
    digest = hashlib.sha256(raw.encode()).hexdigest()
    query = ('SELECT t.username,t.email_norm FROM account_tokens_v1 t JOIN account_auth_v1 a ON a.username=t.username '
             'WHERE t.digest=? AND t.purpose=? AND t.expires_at>? AND a.email_norm=t.email_norm')
    if action == 'reset':
        with connection(store.path) as db:
            if not db.execute(query, (digest, action, int(time.time()))).fetchone():
                return _result(False, _BAD_TOKEN)
    new_hash = _hash(password) if action == 'reset' else None
    with connection(store.path, write=True) as db:
        row = db.execute(query, (digest, action, int(time.time()))).fetchone()
        if not row or block_reason(db, row['username']):
            return _result(False, _BAD_TOKEN)
        username = row['username']
        db.execute('DELETE FROM account_tokens_v1 WHERE digest=?', (digest,))
        if action == 'verify':
            db.execute('UPDATE account_auth_v1 SET verified_at=?,enrollment_pending=0 WHERE username=?',
                       (int(time.time()), username))
            return _result(True, 'Đã xác minh email. Bạn có thể đăng nhập.')
        _set_password(db, username, new_hash)
    return _result(True, 'Đã đặt lại mật khẩu. Hãy đăng nhập lại.', revoked_username=username)


def _sensitive(store, cookie, data, action):
    session = store.session_from_cookie(cookie)
    if not session:
        return _result(False, 'Hãy đăng nhập lại để tiếp tục.')
    username = session['username']
    current = _value(data, 'currentPassword')
    key = _value(data, 'accessKey')
    new_password = _value(data, 'password')
    email = normalize_email(_value(data, 'email'))
    if action == 'change' and not _password_valid(new_password):
        return _result(False, 'Mật khẩu cần từ 12 đến 128 ký tự.')
    if action == 'link' and (not email or _smtp_settings() is None):
        return _result(False, 'Địa chỉ email không hợp lệ.' if not email else _MAIL_UNAVAILABLE)
    with connection(store.path) as db:
        original = _record(db, username)
    if original is None or (original['password_required'] and
                            (not current or not _valid_credential(current, original)[0])):
        return _result(False, _BAD_LOGIN)
    if not original['password_required'] and current and not _valid_credential(current, original)[0]:
        return _result(False, _BAD_LOGIN)
    digest = _hash(new_password) if action == 'change' else None
    with connection(store.path, write=True) as db:
        if _record(db, username) != original or not store._by_cookie(db, cookie, time.time()) or not store._active(db, username):
            return _result(False, _BAD_LOGIN)
        if not original['password_required'] and not current and not (
                store.require_access_key and access_keys.is_key_bound_to_user_in_tx(db, username, key)):
            return _result(False, _BAD_LOGIN)
        if action == 'change':
            _set_password(db, username, digest)
            return _result(True, 'Đã cập nhật mật khẩu. Hãy đăng nhập lại.', revoked_username=username)
        if original['verified_at'] or db.execute('SELECT 1 FROM account_auth_v1 WHERE email_norm=? AND username<>?',
                                                 (email, username)).fetchone():
            return _result(True, _GENERIC)
        db.execute('UPDATE account_auth_v1 SET email_norm=? WHERE username=?', (email, username))
        token = _issue(db, username, email, 'verify')
    queue_mail(email, 'verify', token)
    return _result(True, _GENERIC)


def dispatch(store, action, data, cookie):
    if store.password_signup and action in ('forgot', 'resend', 'verify', 'reset', 'link'):
        return _result(False, 'Tính năng email chưa được bật.')
    if action == 'register':
        try:
            return _register(store, data)
        except _NameTaken:
            return _result(False, 'Tên trong game đã có người dùng. Hãy chọn tên khác.')
    if action == 'recover-legacy':
        return _recover_legacy(store, data)
    if action in ('forgot', 'resend'):
        request_mail(store, normalize_email(_value(data, 'email')), 'reset' if action == 'forgot' else 'verify')
        return _result(True, _GENERIC)
    if action in ('verify', 'reset'):
        return _consume(store, data, action)
    if action in ('change', 'link'):
        return _sensitive(store, cookie, data, action)
    if action == 'status':
        session = store.session_from_cookie(cookie)
        if session:
            with connection(store.path) as db:
                record = _record(db, session['username'])
                named = db.execute('SELECT display_name FROM player_names_v1 WHERE username=?',
                                   (session['username'],)).fetchone()
            if record is not None:
                return dict(success=True, username=session['username'], email=record['email_norm'],
                            displayName=named[0] if named else session['username'],
                            verified=bool(record['verified_at']), passwordRequired=bool(record['password_required']))
        return dict(success=False)
    raise ValueError('Thao tác tài khoản không được hỗ trợ.')
