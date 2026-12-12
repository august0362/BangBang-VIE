"""Small account lifecycle guards shared by HTTP auth and local administration.

No database writes at import/login.  Administration creates its own tables only
when explicitly enabled.  Old installations without those tables retain their
existing login semantics.  Account locks never replace SQLite transactions.
"""
from contextlib import contextmanager
import json
import threading
import time
from datetime import datetime, timezone, timedelta

from bangbang.persistence import storage

_locks = tuple(threading.RLock() for _ in range(256))
_TZ_VN = timezone(timedelta(hours=7))


@contextmanager
def account_lock(username, path=None):
    key = (str(path or storage.database_path()), str(username))
    with _locks[hash(key) % len(_locks)]:
        yield


def has_table(db, name):
    return storage.table_exists(db, name)


def is_deleted(db, username):
    if not has_table(db, 'admin_account_deleted_v1'):
        return False
    return db.execute('SELECT 1 FROM admin_account_deleted_v1 WHERE username=? AND deleted=1',
                      (username,)).fetchone() is not None


def ban_info(db, username):
    if not has_table(db, 'admin_account_banned_v1'):
        return None
    row = db.execute(
        'SELECT username,profile_id,reason,expires_at,changed_at,request_id '
        'FROM admin_account_banned_v1 WHERE username=? AND banned=1',
        (username,),
    ).fetchone()
    if row is None:
        return None
    expires_at = row['expires_at']
    if expires_at is not None and int(expires_at) > 0 and int(expires_at) <= int(time.time()):
        return None
    return dict(
        username=row['username'],
        profile_id=row['profile_id'],
        reason=row['reason'] or 'Vi phạm quy định server',
        expires_at=int(expires_at) if expires_at else None,
        changed_at=int(row['changed_at']),
        request_id=row['request_id'],
    )


def is_banned(db, username):
    return ban_info(db, username) is not None


def blocked(db, username):
    return is_deleted(db, username) or is_banned(db, username)


def block_reason(db, username):
    if is_deleted(db, username):
        return 'Tài khoản đã bị xóa. Liên hệ quản trị server.'
    ban = ban_info(db, username)
    if ban is not None:
        reason = ban['reason'] or 'Vi phạm quy định server'
        if ban['expires_at']:
            until = datetime.fromtimestamp(ban['expires_at'], tz=_TZ_VN).strftime('%d/%m/%Y %H:%M')
            return f'Tài khoản đã bị khóa (Ban) đến {until}: {reason}'
        return f'Tài khoản đã bị khóa vĩnh viễn (Ban): {reason}'
    return None


def valid_user(db, username):
    return not blocked(db, username) and db.execute('SELECT 1 FROM users WHERE username=?',
                                                   (username,)).fetchone() is not None


def record_max_profile_id(db, ident):
    if ident is None or not has_table(db, 'settings'):
        return
    current = 0
    row = db.execute("SELECT value FROM settings WHERE name='max_profile_id_v1'").fetchone()
    if row is not None:
        try:
            current = int(json.loads(row[0]))
        except (TypeError, ValueError):
            current = 0
    greatest = max(current, int(ident))
    db.execute(
        'INSERT INTO settings(name,value) VALUES (?,?) '
        'ON CONFLICT(name) DO UPDATE SET value=excluded.value',
        ('max_profile_id_v1', json.dumps(greatest)),
    )


def next_profile_id(db):
    greatest = int(db.execute('SELECT COALESCE(MAX(profile_id),0) FROM worlds').fetchone()[0])
    if has_table(db, 'admin_account_deleted_v1'):
        greatest = max(greatest, int(db.execute(
            'SELECT COALESCE(MAX(profile_id),0) FROM admin_account_deleted_v1').fetchone()[0]))
    if has_table(db, 'admin_account_banned_v1'):
        greatest = max(greatest, int(db.execute(
            'SELECT COALESCE(MAX(profile_id),0) FROM admin_account_banned_v1').fetchone()[0]))
    if has_table(db, 'settings'):
        row = db.execute("SELECT value FROM settings WHERE name='max_profile_id_v1'").fetchone()
        if row is not None:
            try:
                greatest = max(greatest, int(json.loads(row[0])))
            except (TypeError, ValueError):
                pass
    if greatest >= 0xffffffff:
        raise ValueError('Đã đạt giới hạn mã nhân vật; chưa tạo nhân vật mới.')
    return greatest + 1
