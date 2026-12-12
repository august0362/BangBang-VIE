#!/usr/bin/env python3
"""Mint fresh short-lived native login grants for an isolated B5 run."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, '/opt/bangbang-vie/server')
os.environ['BB_DATABASE'] = '/tmp/b5/b5.sqlite3'
os.environ.pop('BB_REQUIRE_ACCESS_KEY', None)

from bangbang.services.auth_service import Store  # noqa: E402
from bangbang.services import character_service  # noqa: E402
from bangbang.persistence import storage  # noqa: E402

path = '/tmp/b5/clients.json'
creds = json.loads(Path(path).read_text(encoding='utf-8'))
store = Store('/tmp/b5/b5.sqlite3')
out = []
missing = 0
for cred in creds:
    result = store.login(cred['username'], 'b5pass123')
    if not result.get('success'):
        missing += 1
        continue
    ident = character_service.for_username(cred['username'])
    with storage.for_profile(ident):
        state, _ = storage.load_world()
    out.append(dict(username=cred['username'], profile_id=ident,
                    char_uuid=state['char_uuid'], cookie=result['cookie'],
                    login_token=result['loginToken']))
Path(path).write_text(json.dumps(out, indent=1), encoding='utf-8')
print('refreshed', len(out), 'missing', missing)
