"""Game persistence with an explicit SQLite or PostgreSQL backend."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
import threading

from bangbang.application.paths import ROOT, DATA_DIR
DEFAULT_DATABASE = DATA_DIR / 'bangbang.sqlite3'
PROFILE_ID = 30000791  # Existing single-character TCP sandbox, not web account auth.
_profile = ContextVar('bangbang_profile', default=PROFILE_ID)
# Old keys remain valid for Vua36; other characters get independent records.
PERSONAL_SETTINGS = frozenset(('inventory', 'cosmetic_shop_profile', 'crystal_profile',
                               'pk_bot_setup', 'guild_skills', 'booster_profile', 'pve_progress',
                               'pve_stamina'))


def profile_id():
    return _profile.get()


@contextmanager
def for_profile(ident):
    token = _profile.set(int(ident))
    try:
        yield
    finally:
        _profile.reset(token)


def setting_key(name, ident=None):
    ident = profile_id() if ident is None else int(ident)
    if name in PERSONAL_SETTINGS and ident != PROFILE_ID:
        return f'profile:{ident}:{name}'
    return name
SCHEMA_VERSION = 1
# M10 centralized reversible retirement policy: retired tanks remain in SQLite
# ownership/history tables while being excluded from active garage/progression.
from bangbang.persistence.roster_policy import RETIRED_TANKS
DEFERRED_TANKS = RETIRED_TANKS


_tls = threading.local()
_open_conns_lock = threading.Lock()
_open_conns = []
_db_path_cache = [None, None, None]  # (env_val, cwd, Path)


@lru_cache(maxsize=16)
def _resolved_database_raw(path, base):
    return (Path(base) / path).resolve()


class _ResolvedDatabaseProxy:
    def __call__(self, path, base):
        return _resolved_database_raw(path, base)

    def cache_clear(self):
        _resolved_database_raw.cache_clear()
        _db_path_cache[:] = [None, None, None]
        close_cached_connections()


_resolved_database = _ResolvedDatabaseProxy()
_before_close_hooks = []


def register_before_close(hook):
    """Register a callback (e.g., background checkpoint flush) before pooled DB close."""
    if hook not in _before_close_hooks:
        _before_close_hooks.append(hook)


def close_cached_connections():
    """Close all thread-local pooled SQLite connections (used when resetting DB paths in tests)."""
    for hook in list(_before_close_hooks):
        try:
            hook()
        except Exception:
            pass
    with _open_conns_lock:
        conns = list(_open_conns)
        _open_conns.clear()
    pool = getattr(_tls, 'conns', None)
    if pool is not None:
        pool.clear()
    for c in conns:
        try:
            c.close()
        except Exception:
            pass
    if postgres_configured():
        from bangbang.persistence.postgres import close_pool
        close_pool()


def _open_configured_conn(target: Path):
    db = sqlite3.connect(target.as_uri() + '?mode=rw', uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA synchronous=NORMAL')
    db.execute('PRAGMA busy_timeout=10000')
    # One SQLite connection per authenticated GATE/session. A fixed 16 MiB
    # page cache per connection makes 100 concurrent players exceed the 2 GiB
    # container limit, so readers beyond the shared hot set get a small cache.
    with _open_conns_lock:
        live = len(_open_conns)
    cache_kb = -16000 if live < 4 else (-8000 if live < 16 else -1000)
    db.execute(f'PRAGMA cache_size={cache_kb}')
    if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
        db.close()
        raise RuntimeError('Unsupported SQLite schema; run tools/migrate_sqlite.py first')
    return db


def database_path():
    env_val = os.environ.get('BB_DATABASE')
    if env_val is not None and os.path.isabs(env_val):
        # Absolute BB_DATABASE is cwd-independent; avoid a getcwd syscall on
        # every template/buff lookup in the combat and room hot paths.
        if _db_path_cache[0] == env_val and _db_path_cache[2] is not None:
            return _db_path_cache[2]
        resolved = _resolved_database_raw(env_val, '')
        _db_path_cache[:] = [env_val, None, resolved]
        return resolved
    cwd = os.getcwd()
    if _db_path_cache[0] == env_val and _db_path_cache[1] == cwd and _db_path_cache[2] is not None:
        return _db_path_cache[2]
    path = env_val if env_val is not None else str(DEFAULT_DATABASE)
    resolved = _resolved_database_raw(path, '' if os.path.isabs(path) else cwd)
    _db_path_cache[:] = [env_val, cwd, resolved]
    return resolved


def postgres_configured():
    return 'BB_POSTGRES_DSN' in os.environ or 'BB_POSTGRES_DSN_FILE' in os.environ


def table_exists(db, name):
    if getattr(db, 'backend', None) == 'postgresql':
        query = ('SELECT 1 FROM pg_class WHERE relnamespace=current_schema()::regnamespace '
                 "AND relkind='r' AND relname=?")
    else:
        query = "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?"
    return db.execute(query, (name,)).fetchone() is not None


@contextmanager
def connection(path=None, *, write=False):
    if postgres_configured():
        if path is not None and Path(path).resolve() != database_path():
            raise ValueError('Explicit SQLite path does not match the runtime database')
        from bangbang.persistence.postgres import connection as pg_connection
        with pg_connection(write=write) as db:
            yield db
        return
    target = Path(path).resolve() if path is not None else database_path()
    pool = getattr(_tls, 'conns', None)
    if pool is None:
        pool = {}
        _tls.conns = pool
    key = str(target)
    db = pool.get(key)
    reused = db is not None
    if db is None:
        db = _open_configured_conn(target)
        pool[key] = db
        with _open_conns_lock:
            _open_conns.append(db)
    # Prevent stale connection handle if DB file was replaced under this path (e.g. test reset)
    if reused:
        try:
            if db.in_transaction:
                db.rollback()
        except sqlite3.Error:
            pool.pop(key, None)
            try:
                db.close()
            except Exception:
                pass
            db = _open_configured_conn(target)
            pool[key] = db
            with _open_conns_lock:
                _open_conns.append(db)
    try:
        if write:
            db.execute('BEGIN IMMEDIATE')
        yield db
        if write:
            db.commit()
    except BaseException:
        try:
            db.rollback()
        except sqlite3.Error:
            pool.pop(key, None)
            try:
                db.close()
            except Exception:
                pass
        raise


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def template_rows(filename):
    with connection() as db:
        rec = db.execute('SELECT sql_table FROM template_sources WHERE filename=?', (filename,)).fetchone()
        if rec is None:
            raise ValueError(f'Missing template source {filename}')
        return tuple({k: row[k] for k in row.keys() if k != '_ordinal' and row[k] is not None}
                     for row in db.execute(f'SELECT * FROM {quote(rec[0])} ORDER BY _ordinal'))


def setting(name):
    with connection() as db:
        rec = db.execute('SELECT value FROM settings WHERE name=?', (setting_key(name),)).fetchone()
        if rec is None:
            raise ValueError(f'Missing setting {name}')
        return json.loads(rec[0])


def capture_payload(name):
    with connection() as db:
        rec = db.execute('SELECT payload FROM http_bootstrap WHERE name=?', (name,)).fetchone()
        return bytes(rec[0]) if rec else None


def lobby_frames():
    with connection() as db:
        return [bytes(r[0]) for r in db.execute('SELECT frame FROM lobby_frames ORDER BY ordinal')]


def garage():
    with connection() as db:
        now = time.time()
        rows = [json.loads(data) for tank_id, data in db.execute(
            'SELECT tank_id,data FROM garage WHERE profile_id=? ORDER BY ordinal', (profile_id(),))
                if tank_id not in DEFERRED_TANKS]
    rows = [r for r in rows if not 0 < r.get('exist_time', 0) <= now]  # a tank card trial that is over
    from bangbang.gameplay.tanks.registry import REGISTRY
    rows.extend(REGISTRY.custom_garage_records(owned_ids=(r['tank_id'] for r in rows)))
    return rows


def load_world():
    with connection() as db:
        row = db.execute('SELECT state,arena FROM worlds WHERE profile_id=?', (profile_id(),)).fetchone()
        if row is None:
            raise RuntimeError('Missing local character state')
        return json.loads(row[0]), row[1]


def save_world(state, arena_snapshot, *, db=None, before_write=None):
    if db is None:
        with connection() as opened:
            return save_world(state, arena_snapshot, db=opened, before_write=before_write)
    started = time.perf_counter()
    clean = {k: v for k, v in state.items() if k not in ('battle', 'game_token')}
    battle = state.get('battle')
    clean['battle'] = {k: v for k, v in battle.items() if k != 'actions'} if battle else None
    # The GATE thread reuses one connection, but each snapshot is still its own
    # durable transaction. No async queue, reduced synchronous mode or save gap.
    try:
        db.execute('BEGIN IMMEDIATE')
        result = before_write(db) if before_write else None
        db.execute('UPDATE worlds SET state=?,arena=?,updated_ms=? WHERE profile_id=?',
                   (json.dumps(clean, ensure_ascii=False, separators=(',', ':')),
                    arena_snapshot, time.time_ns() // 1_000_000, profile_id()))
        db.commit()
        from bangbang.services import perf_metrics as perf
        perf.observe('sqlite.save_world_ms', (time.perf_counter() - started) * 1000)
        perf.incr('sqlite.save_world_calls')
        return result
    except BaseException:
        db.rollback()
        raise


def backup(destination):
    """SQLite backup API includes committed WAL pages; copying only .sqlite3 does not."""
    if postgres_configured():
        raise RuntimeError('Use the PostgreSQL migration tool to take a backup')
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(destination)
    with connection() as source:
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
        finally:
            target.close()
