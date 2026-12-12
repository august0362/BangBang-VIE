#!/usr/bin/env python3
"""Provision an isolated B5 database from the B2 snapshot.

Creates test accounts b5p000.. with a known password and a character row each.
Never touches the production database.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path('/opt/bangbang-vie')
sys.path.insert(0, str(ROOT / 'server'))


def backup(src: str, dst: str) -> None:
    if os.path.exists(dst):
        os.remove(dst)
    for suffix in ('-wal', '-shm'):
        p = dst + suffix
        if os.path.exists(p):
            os.remove(p)
    with sqlite3.connect(src) as source, sqlite3.connect(dst) as target:
        source.backup(target)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--source', default='/tmp/b5/base.sqlite3')
    ap.add_argument('--dest', default='/tmp/b5/b5.sqlite3')
    ap.add_argument('--accounts', type=int, default=120)
    ap.add_argument('--password', default='b5pass123')
    ap.add_argument('--clients-out', default='/tmp/b5/clients.json')
    args = ap.parse_args()

    Path(args.dest).parent.mkdir(parents=True, exist_ok=True)
    backup(args.source, args.dest)
    os.environ['BB_DATABASE'] = args.dest
    os.environ.pop('BB_REQUIRE_ACCESS_KEY', None)

    from bangbang.services.auth_service import Store
    from bangbang.services import character_service

    store = Store(args.dest)
    store.initialize()
    character_service.initialize()

    created = {}
    for i in range(args.accounts):
        name = f'b5p{i:03d}'
        result = store.login(name, args.password)
        if not result.get('success'):
            print('login failed', name, result)
            return 1
        ident = character_service.for_username(name)
        created[name] = ident
    clients = []
    import json
    from bangbang.persistence import storage
    for name, ident in created.items():
        result = store.login(name, args.password)
        with storage.for_profile(ident):
            state, _ = storage.load_world()
        clients.append(dict(username=name, profile_id=ident, char_uuid=state['char_uuid'],
                            cookie=result['cookie'], login_token=result['loginToken']))
    Path(args.clients_out).write_text(json.dumps(clients, indent=1), encoding='utf-8')
    print('accounts', len(created))
    print('sample', list(created.items())[:3], '...', list(created.items())[-2:])
    print('dest_bytes', os.path.getsize(args.dest))
    print('clients_out', args.clients_out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
