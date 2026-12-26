"""Isolated account lifecycle acceptance checks."""
from contextlib import ExitStack, closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.persistence import storage
from bangbang.services.auth_service import Store
from bangbang.services import access_keys


class AccountAuthTest(unittest.TestCase):
    def test_public_name_is_required_and_unique_across_existing_characters(self):
        import json
        import unicodedata
        from bangbang.services import character_service
        with tempfile.TemporaryDirectory() as directory, ExitStack() as cleanup:
            path = Path(directory) / 'names.sqlite3'
            with closing(sqlite3.connect(path)) as copy, storage.connection() as source:
                source.backup(copy)
                # Isolate the older character and a fresh registration from real credentials.
                copy.execute('DROP TABLE IF EXISTS player_names_v1')
                old = copy.execute('SELECT profile_id,username FROM characters LIMIT 1').fetchone()
                old_state = json.loads(copy.execute('SELECT state FROM worlds WHERE profile_id=?', (old[0],)).fetchone()[0])
                old_state['name'] = 'Rồng Lửa'
                copy.execute('UPDATE worlds SET state=? WHERE profile_id=?', (json.dumps(old_state), old[0]))
                copy.commit()
            cleanup.callback(storage.close_cached_connections)
            store = Store(path, account_auth=True, password_signup=True)
            store.initialize()
            data = dict(username='login_only_qa', password='Test-account-2468')
            self.assertFalse(store.account_action('register', data)['success'])
            for name in (' ', 'ab', 'a'*17, '<b>abc', 'Admin', 'rỒng  lửa', 'a\nb'):
                with self.subTest(name=name):
                    self.assertFalse(store.account_action('register', dict(data, displayName=name))['success'])
            data['displayName'] = unicodedata.normalize('NFD', '  Tia  Chớp  ')
            self.assertTrue(store.account_action('register', data)['success'])
            self.assertFalse(store.account_action('register',
                dict(data, username='other_login_qa', displayName='tia chớp'))['success'])
            store.initialize()
            with storage.connection(path, write=True) as db:
                self.assertIsNone(db.execute("SELECT 1 FROM users WHERE username='other_login_qa'").fetchone())
                self.assertEqual(character_service.for_username(old[1], db), old[0])
                ident = character_service.for_username(data['username'], db)
                self.assertEqual(character_service.for_username(data['username'], db), ident)
                for pid, expected in ((old[0], 'Rồng Lửa'), (ident, 'Tia Chớp')):
                    saved = db.execute('SELECT state FROM worlds WHERE profile_id=?', (pid,)).fetchone()
                    self.assertEqual(json.loads(saved[0])['name'], expected)

    def test_password_signup_works_without_mail_or_key(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as cleanup:
            path = Path(directory) / 'accounts.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                  PRAGMA user_version=1;
                  CREATE TABLE users(username TEXT PRIMARY KEY,salt TEXT NOT NULL,pw TEXT NOT NULL,created INTEGER NOT NULL);
                  CREATE TABLE sessions(token TEXT PRIMARY KEY,username TEXT REFERENCES users(username),cookie TEXT,exp REAL);
                """)
            cleanup.callback(storage.close_cached_connections)
            store = Store(path, account_auth=True, password_signup=True)
            store.initialize()
            data = {'username': 'Người chơi mới', 'displayName': 'Gió  Bấc', 'password': 'Mật khẩu đủ dài 123'}
            with patch('bangbang.services.account_auth.queue_mail') as mail:
                self.assertTrue(store.account_action('register', data)['success'])
                login = store.login('người chơi mới', data['password'])
                self.assertTrue(login['success'])
                self.assertFalse(store.login('Gió Bấc', data['password'])['success'])
                self.assertEqual(store.account_action('status', {}, login['cookie'])['displayName'], 'Gió Bấc')
                self.assertFalse(store.login('Người chơi mới')['success'])
                self.assertFalse(store.account_action('forgot', {'email': 'test@example.test'})['success'])
                self.assertFalse(store.account_action('register', {**data, 'username': 'Ａdmin'})['success'])
                mail.assert_not_called()
            with storage.connection(path) as db:
                account = db.execute('SELECT email_norm,verified_at,password_required,enrollment_pending '
                                     'FROM account_auth_v1').fetchone()
                self.assertEqual(tuple(account), (None, None, 1, 0))
                self.assertEqual(db.execute('SELECT COUNT(*) FROM account_tokens_v1').fetchone()[0], 0)

    def test_access_key_only_account_moves_to_password_once(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as cleanup:
            path = Path(directory) / 'accounts.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                  PRAGMA user_version=1;
                  CREATE TABLE users(username TEXT PRIMARY KEY,salt TEXT NOT NULL,pw TEXT NOT NULL,created INTEGER NOT NULL);
                  CREATE TABLE sessions(token TEXT PRIMARY KEY,username TEXT REFERENCES users(username),cookie TEXT,exp REAL);
                """)
            cleanup.callback(storage.close_cached_connections)
            legacy = Store(path, require_access_key=True)
            legacy.initialize()
            access_keys.initialize(path)
            key = access_keys.issue_key(path=path)['key']
            unused = access_keys.issue_key(path=path)['key']
            old_login = legacy.login('Người chơi cũ', access_key=key)
            self.assertTrue(old_login['success'])

            store = Store(path, account_auth=True)
            store.initialize()
            password = 'Mật khẩu đủ dài 123'
            request = {'accessKey': key, 'password': password}
            self.assertFalse(store.login('', access_key=key)['success'])
            self.assertIsNone(store.session_from_cookie(old_login['cookie']))
            self.assertIsNone(store.session_from_token(old_login['loginToken']))
            self.assertFalse(store.account_action('recover-legacy', {**request, 'accessKey': unused})['success'])
            self.assertTrue(store.account_action('recover-legacy', request)['success'])
            self.assertFalse(store.account_action('recover-legacy', request)['success'])
            self.assertTrue(store.login('Người chơi cũ', password)['success'])
            with storage.connection(path) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM users').fetchone()[0], 1)

    def test_registration_verification_reset_and_revocation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'accounts.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                  PRAGMA user_version=1;
                  CREATE TABLE users(username TEXT PRIMARY KEY,salt TEXT NOT NULL,pw TEXT NOT NULL,created INTEGER NOT NULL);
                  CREATE TABLE sessions(token TEXT PRIMARY KEY,username TEXT REFERENCES users(username),cookie TEXT,exp REAL);
                """)
            store = Store(path, require_access_key=True, account_auth=True)
            store.initialize()
            access_keys.initialize(path)
            key = access_keys.issue_key(path=path)['key']
            with patch('bangbang.services.account_auth.queue_mail') as mail, patch(
                    'bangbang.services.account_auth._smtp_settings', return_value=('mock',)):
                self.assertTrue(store.account_action('register', {
                    'username': 'Thử Nghiệm', 'displayName': 'Sấm Chớp', 'email': 'Test@example.test',
                    'password': 'Mật khẩu đủ dài 123', 'accessKey': key})['success'])
                verify = mail.call_args.args[2]
                self.assertFalse(store.login('', 'Mật khẩu đủ dài 123', key)['success'])
                with storage.connection(path, write=True) as db:
                    db.execute('UPDATE account_tokens_v1 SET expires_at=0')
                self.assertFalse(store.account_action('verify', {'token': verify})['success'])
                self.assertTrue(store.account_action('resend', {'email': 'test@example.test'})['success'])
                verify = mail.call_args.args[2]
                self.assertTrue(store.account_action('verify', {'token': verify})['success'])
                self.assertFalse(store.account_action('verify', {'token': verify})['success'])
                login = store.login('', 'Mật khẩu đủ dài 123', key)
                self.assertTrue(login['success'])
                with storage.connection(path) as db:
                    self.assertTrue(db.execute('SELECT pw FROM users').fetchone()[0].startswith('$argon2id$'))
                store.account_action('forgot', {'email': 'test@example.test'})
                reset = mail.call_args.args[2]
                self.assertTrue(store.account_action('reset', {
                    'token': reset, 'password': 'Mật khẩu mới đủ dài'})['success'])
                self.assertFalse(store.account_action('reset', {
                    'token': reset, 'password': 'Mật khẩu mới đủ dài'})['success'])
                self.assertIsNone(store.session_from_cookie(login['cookie']))
                self.assertIsNone(store.session_from_token(login['loginToken']))
                self.assertTrue(store.login('', 'Mật khẩu mới đủ dài', key)['success'])
            storage.close_cached_connections()


if __name__ == '__main__':
    unittest.main()
