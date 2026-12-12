"""Per-account Access Key gating for restricted online play.

New keys use 130 random bits, a server-side HMAC key and an expiry.
Existing keys are upgraded to HMAC when successfully presented.
When key-gated online mode is active, both new account creation and every
subsequent login/session refresh require a matching active Access Key.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import time
import unicodedata

from bangbang.persistence import storage
from bangbang.services import account_lifecycle as lifecycle

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
_GROUP = r'[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}'
_CANONICAL_RE = re.compile(rf'^BB-{_GROUP}-{_GROUP}-{_GROUP}$')
_COMPACT_RE = re.compile(rf'^BB([ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{{12}})$')
_LONG_RE = re.compile(rf'^BB-?([{ALPHABET}]{{26}})$')
_VALID_STATUSES = frozenset(('all', 'active', 'revoked', 'unused', 'bound', 'expired'))
_KEY_LIFETIME = 365 * 86400


def normalize_key(raw: str | None) -> str | None:
    """Normalize a user-supplied Access Key or return None if malformed."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().upper()
    long_key = _LONG_RE.fullmatch(cleaned)
    if long_key:
        return 'BB-' + long_key[1]
    if _CANONICAL_RE.fullmatch(cleaned):
        return cleaned
    compact = _COMPACT_RE.fullmatch(cleaned)
    if compact:
        body = compact.group(1)
        return f'BB-{body[0:4]}-{body[4:8]}-{body[8:12]}'
    return None


def hash_key(canonical: str) -> str:
    """Resolve legacy Access Key records during migration."""
    return hashlib.sha256(('bb-access-key-v1:' + canonical).encode('ascii')).hexdigest()


def _key_secret(db, *, create=False):
    configured = os.environ.get('BB_ACCESS_KEY_SECRET_FILE')
    if not configured and getattr(db, 'backend', None) == 'postgresql':
        raise RuntimeError('Cần cấu hình BB_ACCESS_KEY_SECRET_FILE cho PostgreSQL.')
    path = Path(configured) if configured else Path(db.execute('PRAGMA database_list').fetchone()[2]).with_suffix('.access-key-secret')
    if create and not configured and not path.exists():
        # Callers create only under the same database's write transaction.
        if db.execute("SELECT 1 FROM access_keys_v1 WHERE key_hash LIKE 'hmac$%' LIMIT 1").fetchone():
            raise RuntimeError('Không tìm thấy khóa bảo vệ Access Key.')
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as file:
            file.write(secrets.token_bytes(32))
            file.flush()
            os.fsync(file.fileno())
    secret = path.read_bytes()
    if len(secret) != 32:
        raise RuntimeError('Khóa bảo vệ Access Key cần đúng 32 byte.')
    return secret


def _digest(db, canonical, *, create=False):
    return 'hmac$' + hmac.new(_key_secret(db, create=create), canonical.encode('ascii'), 'sha256').hexdigest()


def mask_key(canonical: str) -> str:
    """Return a masked display prefix (e.g. BB-ABCD-****-****)."""
    return f'{canonical[:7]}-****-****'


def _generate_raw_key() -> str:
    return 'BB-' + ''.join(secrets.choice(ALPHABET) for _ in range(26))


def _validate_label(label: str | None) -> str:
    if label is None:
        return ''
    if not isinstance(label, str):
        raise ValueError('Ghi chú Access Key không hợp lệ.')
    cleaned = label.strip()
    if len(cleaned) > 80 or any(unicodedata.category(c)[0] == 'C' for c in cleaned):
        raise ValueError('Ghi chú tối đa 80 ký tự và không chứa ký tự điều khiển.')
    return cleaned


def _public_row(row) -> dict:
    return {
        'key_id': row['key_id'],
        'key_prefix': row['key_prefix'],
        'label': row['label'],
        'bound_username': row['bound_username'],
        'status': row['status'],
        'created_at': int(row['created_at']),
        'bound_at': int(row['bound_at']) if row['bound_at'] is not None else None,
        'revoked_at': int(row['revoked_at']) if row['revoked_at'] is not None else None,
        'last_used_at': int(row['last_used_at']) if row['last_used_at'] is not None else None,
        'expires_at': row['expires_at'],
    }


def _ensure_table(db) -> None:
    db.execute(
        'CREATE TABLE IF NOT EXISTS access_keys_v1 ('
        'key_id TEXT PRIMARY KEY,'
        'key_prefix TEXT NOT NULL,'
        'key_hash TEXT NOT NULL UNIQUE,'
        'label TEXT NOT NULL DEFAULT \'\','
        'bound_username TEXT UNIQUE,'
        'status TEXT NOT NULL CHECK(status IN (\'active\', \'revoked\')),'
        'created_at INTEGER NOT NULL,'
        'bound_at INTEGER,'
        'revoked_at INTEGER,'
        'last_used_at INTEGER)'
    )
    if 'expires_at' not in {r['name'] for r in db.execute('PRAGMA table_info(access_keys_v1)')}:
        db.execute('ALTER TABLE access_keys_v1 ADD COLUMN expires_at INTEGER')
    db.execute('CREATE INDEX IF NOT EXISTS idx_access_keys_bound_username ON access_keys_v1(bound_username)')


def initialize(path=None) -> None:
    """Create access_keys_v1 idempotently on explicit startup or admin unlock."""
    with storage.connection(path, write=True) as db:
        _ensure_table(db)
        _key_secret(db, create=True)


def issue_key(label: str = '', *, username: str | None = None, replace=False, path=None) -> dict:
    """Issue a new Access Key, optionally pre-bound to an existing active username."""
    clean_label = _validate_label(label)
    clean_user = None
    if username is not None:
        if not isinstance(username, str):
            raise ValueError('Tên tài khoản không hợp lệ.')
        clean_user = username.strip() or None

    if replace and clean_user is None:
        raise ValueError('Chọn tài khoản trước khi thay mã truy cập.')
    now = int(time.time())
    if clean_user is not None:
        with lifecycle.account_lock(clean_user, path), storage.connection(path, write=True) as db:
            _ensure_table(db)
            if not lifecycle.valid_user(db, clean_user):
                raise ValueError('Tài khoản không tồn tại hoặc đã bị xóa.')
            existing = db.execute(
                'SELECT key_id FROM access_keys_v1 WHERE bound_username=? LIMIT 1',
                (clean_user,),
            ).fetchone()
            if existing is not None:
                if not replace:
                    raise ValueError('Tài khoản này đã được gắn Access Key.')
                return _insert_key(db, clean_label, clean_user, now, replace_id=existing['key_id'])
            if replace:
                raise ValueError('Tài khoản này chưa có mã truy cập để thay.')
            return _insert_key(db, clean_label, clean_user, now)

    with storage.connection(path, write=True) as db:
        _ensure_table(db)
        return _insert_key(db, clean_label, None, now)


def _insert_key(db, label: str, bound_username: str | None, now: int, *, replace_id=None) -> dict:
    for _ in range(16):
        raw_key = _generate_raw_key()
        digest = _digest(db, raw_key, create=True)
        if db.execute('SELECT 1 FROM access_keys_v1 WHERE key_hash=? LIMIT 1', (digest,)).fetchone() is None:
            break
    else:
        raise RuntimeError('Không tạo được Access Key duy nhất.')
    key_id = replace_id or secrets.token_hex(8)
    prefix = mask_key(raw_key)
    bound_at = now if bound_username is not None else None
    expires_at = now + _KEY_LIFETIME
    if replace_id:
        db.execute("UPDATE access_keys_v1 SET key_prefix=?,key_hash=?,label=?,status='active',"
                   'created_at=?,bound_at=?,revoked_at=NULL,last_used_at=NULL,expires_at=? WHERE key_id=?',
                   (prefix, digest, label, now, bound_at, expires_at, key_id))
        db.execute('DELETE FROM sessions WHERE username=?', (bound_username,))
    else:
        db.execute(
            'INSERT INTO access_keys_v1 '
            '(key_id,key_prefix,key_hash,label,bound_username,status,created_at,bound_at,expires_at) '
            'VALUES (?,?,?,?,?,?,?,?,?)',
            (key_id, prefix, digest, label, bound_username, 'active', now, bound_at, expires_at),
        )
    return {
        'key_id': key_id,
        'key': raw_key,
        'key_prefix': prefix,
        'label': label,
        'bound_username': bound_username,
        'status': 'active',
        'created_at': now,
        'bound_at': bound_at,
        'revoked_at': None,
        'last_used_at': None,
        'expires_at': expires_at,
    }


def list_keys(query: str = '', status: str = 'all', offset: int = 0, limit: int = 50, *, path=None) -> dict:
    """List issued Access Keys without exposing key_hash or plaintext keys."""
    if status not in _VALID_STATUSES:
        raise ValueError('Bộ lọc trạng thái Access Key không hợp lệ.')
    offset = max(0, int(offset))
    limit = max(1, min(100, int(limit)))
    clean_query = (query or '').strip().lower()

    with storage.connection(path) as db:
        if not lifecycle.has_table(db, 'access_keys_v1'):
            return {'rows': [], 'total': 0, 'offset': offset, 'limit': limit}
        clauses = []
        args = []
        if status == 'active':
            clauses.append("status='active' AND (expires_at IS NULL OR expires_at>?)")
            args.append(int(time.time()))
        elif status == 'revoked':
            clauses.append("status='revoked'")
        elif status == 'unused':
            clauses.append("status='active' AND bound_username IS NULL AND (expires_at IS NULL OR expires_at>?)")
            args.append(int(time.time()))
        elif status == 'bound':
            clauses.append('bound_username IS NOT NULL')
        elif status == 'expired':
            clauses.append('expires_at<=?')
            args.append(int(time.time()))
        if clean_query:
            like = f'%{clean_query}%'
            clauses.append(
                "(LOWER(key_id) LIKE ? OR LOWER(key_prefix) LIKE ? OR LOWER(label) LIKE ? "
                "OR LOWER(COALESCE(bound_username, '')) LIKE ?)"
            )
            args.extend([like, like, like, like])
        where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
        total = int(db.execute(f'SELECT COUNT(*) FROM access_keys_v1 {where}', args).fetchone()[0])
        rows = db.execute(
            f'SELECT key_id, key_prefix, label, bound_username, status, created_at, bound_at, revoked_at, last_used_at, expires_at '
            f'FROM access_keys_v1 {where} ORDER BY created_at DESC, key_id DESC LIMIT ? OFFSET ?',
            [*args, limit, offset],
        ).fetchall()
        return {'rows': [_public_row(r) for r in rows], 'total': total, 'offset': offset, 'limit': limit}


def find_key_id(identifier: str, *, path=None) -> str | None:
    """Resolve a key_id directly or by bound_username (for CLI convenience)."""
    ident = (identifier or '').strip()
    if not ident:
        return None
    with storage.connection(path) as db:
        if not lifecycle.has_table(db, 'access_keys_v1'):
            return None
        row = db.execute(
            'SELECT key_id FROM access_keys_v1 WHERE key_id=? OR bound_username=? LIMIT 1',
            (ident, ident),
        ).fetchone()
        return row['key_id'] if row is not None else None


def revoke_key(key_id: str, *, path=None) -> dict:
    """Revoke an Access Key and immediately invalidate all sessions of its bound account."""
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError('Mã định danh key không hợp lệ.')
    key_id = key_id.strip()
    with storage.connection(path) as db:
        if not lifecycle.has_table(db, 'access_keys_v1'):
            raise ValueError('Không tìm thấy mã truy cập.')
        row = db.execute('SELECT bound_username FROM access_keys_v1 WHERE key_id=? LIMIT 1', (key_id,)).fetchone()
    if row is None:
        raise ValueError('Không tìm thấy mã truy cập.')
    bound = row['bound_username']
    now = int(time.time())

    def _apply(db):
        db.execute("UPDATE access_keys_v1 SET status='revoked', revoked_at=? WHERE key_id=?", (now, key_id))
        if bound:
            db.execute('DELETE FROM sessions WHERE username=?', (bound,))
        updated = db.execute(
            'SELECT key_id, key_prefix, label, bound_username, status, created_at, bound_at, revoked_at, last_used_at, expires_at '
            'FROM access_keys_v1 WHERE key_id=? LIMIT 1',
            (key_id,),
        ).fetchone()
        return _public_row(updated)

    if bound:
        with lifecycle.account_lock(bound, path), storage.connection(path, write=True) as db:
            return _apply(db)
    with storage.connection(path, write=True) as db:
        return _apply(db)


def reactivate_key(key_id: str, *, path=None) -> dict:
    """Re-enable a previously revoked Access Key."""
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError('Mã định danh key không hợp lệ.')
    key_id = key_id.strip()
    with storage.connection(path, write=True) as db:
        if not lifecycle.has_table(db, 'access_keys_v1'):
            raise ValueError('Không tìm thấy mã truy cập.')
        cur = db.execute("UPDATE access_keys_v1 SET status='active', revoked_at=NULL WHERE key_id=? "
                         "AND (expires_at IS NULL OR expires_at>?)", (key_id, int(time.time())))
        if cur.rowcount != 1:
            raise ValueError('Mã truy cập không tồn tại hoặc đã hết hạn. Hãy cấp mã mới.')
        updated = db.execute(
            'SELECT key_id, key_prefix, label, bound_username, status, created_at, bound_at, revoked_at, last_used_at, expires_at '
            'FROM access_keys_v1 WHERE key_id=? LIMIT 1',
            (key_id,),
        ).fetchone()
        return _public_row(updated)


def _active_key(db, canonical):
    if not canonical or not lifecycle.has_table(db, 'access_keys_v1'):
        return None
    legacy = hash_key(canonical) if len(canonical) == 17 else None
    try:
        digest = _digest(db, canonical)
    except FileNotFoundError:
        if os.environ.get('BB_ACCESS_KEY_SECRET_FILE'):
            raise
        digest = None
    return db.execute(
        "SELECT key_id,key_hash,bound_username FROM access_keys_v1 WHERE key_hash IN (?,?) "
        "AND status='active' AND (expires_at IS NULL OR expires_at>?) LIMIT 1",
        (digest, legacy, int(time.time())),
    ).fetchone()


def _matches_account(db, row, username, *, is_new_user, has_password):
    if row is None:
        return False
    if row['bound_username'] is not None:
        return not is_new_user and row['bound_username'] == username
    if not (is_new_user or has_password):
        return False
    return db.execute('SELECT 1 FROM access_keys_v1 WHERE bound_username=?', (username,)).fetchone() is None


def can_use_key_in_tx(db, username, raw_key, *, is_new_user, has_password):
    row = _active_key(db, normalize_key(raw_key))
    return _matches_account(db, row, username, is_new_user=is_new_user, has_password=has_password)


def verify_or_bind_in_tx(db, username: str, raw_key: str, *, is_new_user: bool) -> tuple[bool, str]:
    """Bind once and migrate a legacy digest after the account has been verified."""
    canonical = normalize_key(raw_key)
    row = _active_key(db, canonical)
    if not _matches_account(db, row, username, is_new_user=is_new_user, has_password=True):
        return False, 'Mã truy cập không hợp lệ hoặc đã hết hạn.'
    now = int(time.time())
    digest = row['key_hash']
    if not digest.startswith('hmac$'):
        digest = _digest(db, canonical, create=True)
    db.execute('UPDATE access_keys_v1 SET key_hash=?,bound_username=?,bound_at=COALESCE(bound_at,?),'
               'last_used_at=? WHERE key_id=?', (digest, username, now, now, row['key_id']))
    return True, ''


def key_binding_in_tx(db, raw_key: str) -> str | None:
    """Return the username, an empty string for an unused key, or None for an inactive key."""
    row = _active_key(db, normalize_key(raw_key))
    return None if row is None else row['bound_username'] or ''


def lookup_bound_username_in_tx(db, raw_key: str) -> str | None:
    """Return bound_username for an active Access Key, or None."""
    return key_binding_in_tx(db, raw_key) or None


def lookup_bound_username(raw_key: str) -> str | None:
    with storage.connection() as db:
        return lookup_bound_username_in_tx(db, raw_key)


def is_key_bound_to_user_in_tx(db, username: str, raw_key: str) -> bool:
    """Return True iff raw_key is active and already bound 1:1 to username."""
    bound = lookup_bound_username_in_tx(db, raw_key)
    return bound is not None and bound == username


def user_has_active_key(db, username: str) -> bool:
    """Return True if username is bound to an active Access Key."""
    if not lifecycle.has_table(db, 'access_keys_v1'):
        return False
    return db.execute(
        "SELECT 1 FROM access_keys_v1 WHERE bound_username=? AND status='active' "
        "AND (expires_at IS NULL OR expires_at>?) LIMIT 1",
        (username, int(time.time())),
    ).fetchone() is not None
