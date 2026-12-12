"""Run with python -B tools/test_security.py using temporary SQLite databases."""
import hashlib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.network import http_server
from bangbang.persistence import storage
from bangbang.services import access_keys, auth_service


class AccountSecurityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(storage.close_cached_connections)
        self.path = Path(self.tmp.name) / 'game.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript('''
                PRAGMA user_version=1;
                CREATE TABLE users(username TEXT PRIMARY KEY,salt TEXT,pw TEXT,created INTEGER);
                CREATE TABLE sessions(token TEXT PRIMARY KEY,username TEXT REFERENCES users(username),cookie TEXT,exp REAL);
            ''')
        available = patch.object(auth_service, '_maintenance_block', return_value=None)
        available.start()
        self.addCleanup(available.stop)
        self.store = auth_service.Store(self.path)
        initialize = getattr(self.store, 'initialize', None)
        if initialize:
            initialize()

    def test_password_login_upgrades_existing_hash(self):
        password = 'test password phrase'
        with storage.connection(self.path, write=True) as db:
            digest = hashlib.sha256(('legacy-salt' + password).encode()).hexdigest()
            db.execute('INSERT INTO users VALUES (?,?,?,0)', ('tester', 'legacy-salt', digest))
        self.assertTrue(self.store.login('tester', password)['success'])
        with storage.connection(self.path) as db:
            saved = db.execute('SELECT pw FROM users').fetchone()[0]
        self.assertTrue(saved.startswith('scrypt$'))
        self.assertFalse(self.store.login('tester', 'wrong password')['success'])

    def test_logout_revokes_every_grant_issued_to_the_browser(self):
        first = self.store.login('tester', 'test password phrase')
        second = self.store.refresh_from_cookie(first['cookie'])
        other_browser = self.store.login('tester', 'test password phrase')
        self.assertIsNotNone(self.store.session_from_token(second['loginToken']))
        self.store.logout_cookie(first['cookie'])
        self.assertIsNone(self.store.session_from_token(first['loginToken']))
        self.assertIsNone(self.store.session_from_token(second['loginToken']))
        self.assertIsNone(self.store.session_from_cookie(first['cookie']))
        self.assertIsNotNone(self.store.session_from_token(other_browser['loginToken']))

    def test_new_access_key_is_long_and_expires(self):
        record = access_keys.issue_key(path=self.path)
        self.assertEqual(len(record['key']), 29)
        self.assertGreater(record['expires_at'], record['created_at'])
        with storage.connection(self.path) as db:
            self.assertTrue(db.execute('SELECT key_hash FROM access_keys_v1').fetchone()[0].startswith('hmac$'))

    def test_legacy_key_migrates_and_rotation_revokes_sessions(self):
        self.store.require_access_key = True
        access_keys.initialize(self.path)
        old = 'BB-' + '-'.join('AAAA' for _ in range(3))
        with storage.connection(self.path, write=True) as db:
            db.execute("INSERT INTO access_keys_v1 (key_id,key_prefix,key_hash,status,created_at) "
                       "VALUES ('fixture','BB-AAAA',?,'active',0)", (access_keys.hash_key(old),))
        session = self.store.login('tester', access_key=old)
        self.assertTrue(session['success'])
        self.assertTrue(self.store.login('', access_key=old)['success'])
        with storage.connection(self.path) as db:
            self.assertTrue(db.execute('SELECT key_hash FROM access_keys_v1').fetchone()[0].startswith('hmac$'))
        record = access_keys.issue_key(username='tester', replace=True, path=self.path)
        self.assertIsNone(self.store.session_from_token(session['loginToken']))
        self.assertFalse(self.store.login('tester', access_key=old)['success'])
        self.assertTrue(self.store.login('', access_key=record['key'])['success'])

    def test_key_login_distinguishes_account_creation_from_sign_in(self):
        self.store.require_access_key = True
        key = access_keys.issue_key(path=self.path)['key']

        result = self.store.login('', access_key=key)
        self.assertFalse(result['success'])
        self.assertIn('để tạo tài khoản', result['message'])
        self.assertTrue(self.store.login('tester', access_key=key)['success'])

        for username in ('tester', 'other-user'):
            result = self.store.login(username, access_key=key)
            self.assertFalse(result['success'])
            self.assertIn('đã có tài khoản', result['message'])
        result = self.store.login('', access_key=key)
        self.assertTrue(result['success'])
        self.assertEqual(result['username'], 'tester')

    def test_inactive_key_does_not_disclose_account_binding(self):
        self.store.require_access_key = True
        record = access_keys.issue_key(path=self.path)
        self.assertTrue(self.store.login('tester', access_key=record['key'])['success'])
        access_keys.revoke_key(record['key_id'], path=self.path)

        with_name = self.store.login('tester', access_key=record['key'])
        without_name = self.store.login('', access_key=record['key'])
        self.assertFalse(with_name['success'])
        self.assertEqual(with_name, without_name)

    def test_expiration_restricts_renewal_and_prunes_grants(self):
        login = self.store.login('tester', 'test password phrase')
        with storage.connection(self.path, write=True) as db:
            db.execute('UPDATE sessions SET absolute_exp=0 WHERE cookie=?', (login['cookie'],))
        self.assertIsNone(self.store.refresh_from_cookie(login['cookie']))
        self.assertIsNone(self.store.session_from_token(login['loginToken']))
        with storage.connection(self.path, write=True) as db:
            db.execute('UPDATE sessions SET exp=0 WHERE cookie=?', (login['cookie'],))
        self.store.prune()
        with storage.connection(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_login_grants').fetchone()[0], 0)


class RequestSecurityTest(unittest.TestCase):
    def test_login_rate_limit_has_an_independent_account_bucket(self):
        limiter = http_server._LoginRateLimiter(max_failures=2)
        self.assertTrue(limiter.allow('192.0.2.1', 'tester'))
        self.assertTrue(limiter.allow('192.0.2.2', 'tester'))
        self.assertFalse(limiter.allow('192.0.2.3', 'tester'))
        self.assertTrue(limiter.allow('192.0.2.3', 'other'))

    def test_browser_mutations_require_configured_https_origin(self):
        headers = Message()
        headers['Content-Type'] = 'application/json'
        request = SimpleNamespace(headers=headers)
        origin = 'https://game.example'
        with patch.object(http_server, 'PUBLIC_ORIGIN', origin):
            self.assertFalse(http_server._valid_browser_post(request))
            headers['Origin'] = origin
            self.assertTrue(http_server._valid_browser_post(request))
            headers['Sec-Fetch-Site'] = 'cross-site'
            self.assertFalse(http_server._valid_browser_post(request))

    def test_managed_origin_parses_configuration_on_startup(self):
        self.assertEqual(http_server._configured_public_origin('https://game.example/'), 'https://game.example')
        with self.assertRaises(ValueError):
            http_server._configured_public_origin('https://game.example/game')


if __name__ == '__main__':
    unittest.main()
