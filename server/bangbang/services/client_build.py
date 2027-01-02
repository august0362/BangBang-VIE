"""Only the web client shipped with this server process may play.

``current()`` fingerprints ``client/dist`` once per process. The game page carries
that value, every game connection must repeat it, and a page from an earlier
deployment is refused and reloads itself (client/dist/entry/server-status.js).
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import time

from bangbang.application.paths import CLIENT_DIST_DIR
from bangbang.persistence import storage

PLACEHOLDER = '__BB_CLIENT_BUILD__'
SETTING = 'client_build_v1'
OUTDATED = 'Đã có bản cập nhật mới. Hãy tải lại trang (phím F5) để vào chơi.'
_PLAYER_FILES = ('index.html', 'asset-router.js', 'bundles', 'entry')
_SIDECARS = ('.gz', '.br')


@lru_cache(maxsize=1)
def current() -> str:
    digest = hashlib.sha256()
    for name in _PLAYER_FILES:
        root = CLIENT_DIST_DIR / name
        for path in sorted(root.rglob('*')) if root.is_dir() else (root,):
            if path.is_file() and path.suffix not in _SIDECARS:
                digest.update(path.relative_to(CLIENT_DIST_DIR).as_posix().encode() + b'\0')
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


def game_page() -> bytes:
    from bangbang.gameplay.modifiers.battle_levels import row
    html = (CLIENT_DIST_DIR / 'index.html').read_bytes()
    # Same mode and table as grant(). The last level needs no more EXP.
    costs = [int(row(level)['nExp']) for level in range(1, 21)]
    html = html.replace(b'__BB_BATTLE_EXP__', json.dumps(costs).encode())
    return html.replace(PLACEHOLDER.encode(), current().encode())


def cancel_outdated_battles(db) -> int:
    """After an update, close saved solo battles that belong to the old client.

    Caller owns the write transaction and runs this before players can connect.
    Shared rooms are closed by multiplayer recovery. An unfinished battle never
    changes rating or rewards.
    """
    from bangbang.services.prebattle_selection import restore_primary

    row = db.execute('SELECT value FROM settings WHERE name=?', (SETTING,)).fetchone()
    if row and row[0] == current():
        return 0
    cancelled = 0
    for ident, raw in [tuple(r) for r in db.execute('SELECT profile_id,state FROM worlds')]:
        state = json.loads(raw)
        if not state.get('battle') or state.get('multiplayer_room_id'):
            continue
        records = [json.loads(r[0]) for r in db.execute(
            'SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal', (ident,))]
        restore_primary(state, records)
        state['room'] = state['battle'] = None
        db.execute('UPDATE worlds SET state=?,arena=NULL,updated_ms=? WHERE profile_id=?',
                   (json.dumps(state, ensure_ascii=False, separators=(',', ':')),
                    time.time_ns() // 1_000_000, ident))
        cancelled += 1
    db.execute('INSERT INTO settings(name,value) VALUES (?,?) '
               'ON CONFLICT(name) DO UPDATE SET value=excluded.value', (SETTING, current()))
    return cancelled
