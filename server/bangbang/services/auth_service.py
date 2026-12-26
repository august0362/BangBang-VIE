"""Passwords, browser sessions and short-lived native login grants."""
import hashlib
import secrets
import threading
import time

from bangbang.persistence.storage import connection
from bangbang.services import access_keys
from bangbang.services.account_lifecycle import account_lock, block_reason, valid_user


IDLE_SECONDS = 3600
MAX_SESSION_SECONDS = 12 * 3600
GRANT_SECONDS = 300
_KDF_SLOTS = threading.BoundedSemaphore(3)
_LOGIN_ERROR = 'Thông tin đăng nhập hoặc mã truy cập không hợp lệ.'
_KEY_ALREADY_BOUND = 'Mã này đã có tài khoản. Hãy để trống tên tài khoản để vào game.'


def _maintenance_block(db, username):
    from bangbang.services import server_telemetry
    maint = server_telemetry.get_maintenance(db=db)
    if maint.get('enabled') and not (maint.get('allow_admin') and username == 'admin'):
        return maint.get('message') or 'Server đang bảo trì tạm thời. Vui lòng quay lại sau.'
    return None


def hash_pw(password, salt):
    with _KDF_SLOTS:
        digest = hashlib.scrypt(password.encode('utf-8'), salt=salt.encode('ascii'),
                                n=2**15, r=8, p=3, maxmem=64 * 1024 * 1024, dklen=32)
    return 'scrypt$' + digest.hex()


def _verify_pw(password, user):
    saved, salt = user['pw'], user['salt']
    legacy = not saved.startswith('scrypt$')
    actual = (hashlib.sha256((salt + password).encode('utf-8')).hexdigest()
              if legacy else hash_pw(password, salt))
    return secrets.compare_digest(saved, actual), legacy


def _grant(db, parent, now):
    token = secrets.token_hex(16)
    db.execute('INSERT INTO native_login_grants VALUES (?,?,?)', (token, parent, now + GRANT_SECONDS))
    db.execute('DELETE FROM native_login_grants WHERE parent=? AND token IN ('
               'SELECT token FROM native_login_grants WHERE parent=? '
               'ORDER BY CASE WHEN token=? THEN 0 ELSE 1 END, exp DESC,token '
               'LIMIT 9223372036854775807 OFFSET 8)', (parent, parent, token))
    return token


class Store:
    def __init__(self, path=None, *, require_access_key=False, account_auth=False, password_signup=False):
        self.path = path
        self.require_access_key = bool(require_access_key)
        self.account_auth = bool(account_auth)
        self.password_signup = bool(password_signup)
        self.single_device = False

    def account_action(self, action, data, cookie=None):
        from bangbang.services.account_auth import dispatch
        return dispatch(self, action, data, cookie)

    def initialize(self):
        with connection(self.path, write=True) as db:
            if 'absolute_exp' not in {r['name'] for r in db.execute('PRAGMA table_info(sessions)')}:
                db.execute('ALTER TABLE sessions ADD COLUMN absolute_exp REAL')
                db.execute('UPDATE sessions SET absolute_exp=exp')
            db.execute('CREATE INDEX IF NOT EXISTS sessions_exp ON sessions(exp)')
            db.execute('CREATE INDEX IF NOT EXISTS sessions_user ON sessions(username)')
            db.execute('CREATE TABLE IF NOT EXISTS native_login_grants ('
                       'token TEXT PRIMARY KEY, parent TEXT NOT NULL REFERENCES sessions(token) ON DELETE CASCADE, '
                       'exp REAL NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS native_login_grants_parent ON native_login_grants(parent)')
            db.execute('CREATE INDEX IF NOT EXISTS native_login_grants_exp ON native_login_grants(exp)')
            if self.account_auth:
                from bangbang.services.account_auth import ensure_schema
                ensure_schema(db)

    def prune(self):
        now = time.time()
        with connection(self.path, write=True) as db:
            db.execute('DELETE FROM sessions WHERE exp<=?', (now,))
            db.execute('DELETE FROM native_login_grants WHERE exp<=?', (now,))

    def _mint(self, db, username):
        now = time.time()
        parent, cookie = secrets.token_hex(16), secrets.token_hex(16)
        db.execute('INSERT INTO sessions (token,username,cookie,exp,absolute_exp) VALUES (?,?,?,?,?)',
                   (parent, username, cookie, now + IDLE_SECONDS, now + MAX_SESSION_SECONDS))
        return _grant(db, parent, now), cookie

    def _replace_devices(self, db, username, cookie):
        """End the account's sessions on other browsers; absolute_exp=0 marks them as replaced."""
        if not self.single_device:
            return []
        old = [row[0] for row in db.execute(
            'SELECT cookie FROM sessions WHERE username=? AND cookie<>? AND absolute_exp>0', (username, cookie or ''))]
        db.execute('UPDATE sessions SET absolute_exp=0 WHERE username=? AND cookie<>?', (username, cookie or ''))
        return old

    def was_replaced(self, cookie):
        if not cookie:
            return False
        with connection(self.path) as db:
            return db.execute('SELECT 1 FROM sessions WHERE cookie=? AND absolute_exp=0', (cookie,)).fetchone() is not None

    def _active(self, db, username):
        if self.account_auth:
            account = db.execute('SELECT password_required,enrollment_pending FROM account_auth_v1 WHERE username=?',
                                 (username,)).fetchone()
            if (account and account['enrollment_pending']) or (
                    not self.require_access_key and (not account or not account['password_required'])):
                return False
        return (valid_user(db, username) and not _maintenance_block(db, username)
                and (not self.require_access_key or access_keys.user_has_active_key(db, username)))

    def login(self, username, password='', access_key='', cookie=None):
        username = (username or '').strip()
        password = '' if password is None else str(password)
        access_key = '' if access_key is None else str(access_key)
        if len(password) > 256 or '\0' in password:
            return dict(success=False, message=_LOGIN_ERROR)
        try:
            username.encode('utf-8')
            password.encode('utf-8')
        except UnicodeEncodeError:
            return dict(success=False, message=_LOGIN_ERROR)
        if self.account_auth:
            from bangbang.services.account_auth import login
            return login(self, username, password, access_key, cookie)
        key_signup = self.require_access_key and bool(username)
        if self.require_access_key:
            with connection(self.path) as db:
                binding = access_keys.key_binding_in_tx(db, access_key)
            if binding is None:
                return dict(success=False, message=_LOGIN_ERROR)
            if key_signup and binding:
                return dict(success=False, message=_KEY_ALREADY_BOUND)
            if not key_signup:
                if not binding:
                    return dict(success=False, message='Nhập tên để tạo tài khoản bằng mã này.')
                username = binding
        local_test = not self.require_access_key and username == '1' and bool(password)
        if not local_test and (not 3 <= len(username) <= 32 or
                               (not self.require_access_key and len(password) < 6)):
            return dict(success=False, message=_LOGIN_ERROR)
        with account_lock(username, self.path):
            with connection(self.path) as db:
                user = db.execute('SELECT salt,pw FROM users WHERE username=?', (username,)).fetchone()
                if self.require_access_key and not access_keys.can_use_key_in_tx(
                        db, username, access_key, is_new_user=user is None, has_password=bool(password)):
                    return dict(success=False, message=_LOGIN_ERROR)

            identity = None
            if user is None:
                salt = secrets.token_hex(16)
                identity = salt, hash_pw(password or secrets.token_hex(24), salt)
            elif password:
                correct, legacy = _verify_pw(password, user)
                if not correct:
                    return dict(success=False, message=_LOGIN_ERROR)
                if legacy:
                    salt = secrets.token_hex(16)
                    identity = salt, hash_pw(password, salt)

            with connection(self.path, write=True) as db:
                current = db.execute('SELECT salt,pw FROM users WHERE username=?', (username,)).fetchone()
                if current != user:
                    return dict(success=False, message=_LOGIN_ERROR)
                maint_msg = _maintenance_block(db, username)
                if maint_msg:
                    return dict(success=False, maintenance=True, message=maint_msg)
                if block_reason(db, username):
                    return dict(success=False, message=_LOGIN_ERROR)
                if self.require_access_key:
                    if key_signup and access_keys.lookup_bound_username_in_tx(db, access_key):
                        return dict(success=False, message=_KEY_ALREADY_BOUND)
                    if not access_keys.can_use_key_in_tx(
                            db, username, access_key, is_new_user=user is None, has_password=bool(password)):
                        return dict(success=False, message=_LOGIN_ERROR)
                    ok, _ = access_keys.verify_or_bind_in_tx(db, username, access_key, is_new_user=user is None)
                    if not ok:
                        return dict(success=False, message=_LOGIN_ERROR)
                if user is None:
                    db.execute('INSERT INTO users VALUES (?,?,?,?)', (username, *identity, int(time.time())))
                elif identity:
                    db.execute('UPDATE users SET salt=?,pw=? WHERE username=?', (*identity, username))
                replaced = self._replace_devices(db, username, cookie)
                token, cookie = self._mint(db, username)
        return dict(success=True, username=username, loginToken=token, cookie=cookie, replaced=replaced)

    def session_from_token(self, token, expected_username=None):
        if not token:
            return None
        with connection(self.path) as db:
            now = time.time()
            row = db.execute(
                'SELECT s.username,s.cookie,s.exp FROM native_login_grants g JOIN sessions s ON s.token=g.parent '
                'WHERE g.token=? AND g.exp>? AND s.exp>? AND s.absolute_exp>?',
                (token, now, now, now),
            ).fetchone()
            if row is None or (expected_username is not None and row['username'] != expected_username):
                return None
            return dict(row) if self._active(db, row['username']) else None

    def _by_cookie(self, db, cookie, now):
        return db.execute('SELECT * FROM sessions WHERE cookie=? AND exp>? AND absolute_exp>? LIMIT 1',
                          (cookie, now, now)).fetchone()

    def session_from_cookie(self, cookie):
        if not cookie:
            return None
        with connection(self.path) as db:
            row = self._by_cookie(db, cookie, time.time())
            if row is None or not self._active(db, row['username']):
                return None
            if row['exp'] >= time.time() + IDLE_SECONDS - 300 or row['exp'] >= row['absolute_exp']:
                return dict(username=row['username'], cookie=cookie, exp=row['exp'])
        return self._renew_cookie(cookie)

    def _renew_cookie(self, cookie, *, mint=False):
        with connection(self.path, write=True) as db:
            now = time.time()
            row = self._by_cookie(db, cookie, now)
            if row is None or not self._active(db, row['username']):
                return None
            exp = min(now + IDLE_SECONDS, row['absolute_exp'])
            db.execute('UPDATE sessions SET exp=? WHERE token=?', (exp, row['token']))
            if mint:
                token = _grant(db, row['token'], now)
                return dict(success=True, username=row['username'], loginToken=token)
            return dict(username=row['username'], cookie=cookie, exp=exp)

    def refresh_from_cookie(self, cookie):
        return self._renew_cookie(cookie, mint=True) if cookie else None

    def mint_flash_token(self, username):
        with account_lock(username, self.path), connection(self.path, write=True) as db:
            return self._mint(db, username)[0] if self._active(db, username) else None

    def auto_login(self, username):
        if self.require_access_key or not username:
            return None
        username = username.strip()
        with account_lock(username, self.path), connection(self.path, write=True) as db:
            if not self._active(db, username):
                return None
            token, cookie = self._mint(db, username)
            return dict(success=True, username=username, loginToken=token, cookie=cookie)

    def logout_cookie(self, cookie):
        if cookie:
            with connection(self.path, write=True) as db:
                db.execute('DELETE FROM sessions WHERE cookie=?', (cookie,))
