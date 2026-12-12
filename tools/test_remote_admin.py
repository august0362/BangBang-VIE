"""Regression tests for admin credentials and previews across SSH."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.network.admin_routes import Access
from bangbang.network import admin_control_server, admin_routes
from bangbang.network.admin_ssh import SSHAdmin


class SSHAdminTests(unittest.TestCase):
    def setUp(self):
        self.remote = SSHAdmin('ubuntu@example.invalid')
        self.secret = 'a' * 64
        self.access = Access(self.secret)
        self.cookie, self.session = self.access.unlock(self.secret)

    def call(self, action, body, response, *, session=None):
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(response))
        with patch('bangbang.network.admin_ssh.subprocess.run', return_value=completed) as run:
            result = self.remote('POST', '/api/admin/' + action, body, self.access, session or self.session)
        command = run.call_args.args[0]
        payload = json.loads(run.call_args.kwargs['input'])
        wire = json.dumps([command, payload])
        for credential in (self.secret, self.cookie, self.session['csrf'], self.session['session_id']):
            self.assertNotIn(credential, wire)
        self.assertNotIn('-L', command)
        return result, payload['request']

    def test_preview_proof_is_kept_local_and_bound_to_its_session(self):
        digest = 'b' * 64
        preview, _ = self.call('accounts/preview', {}, [200, {'ok': True}, digest])
        token = preview[1]['preview_token']
        self.assertTrue(self.access.check_proof(self.session, token, digest))

        _, request = self.call('accounts/execute', {'preview_token': token}, [200, {'ok': True}, None])
        self.assertEqual(request['preview_digest'], digest)
        self.assertNotIn(token, json.dumps(request))

        _, other_session = self.access.unlock(self.secret)
        _, request = self.call('accounts/execute', {'preview_token': token}, [409, {'ok': False}, None],
                               session=other_session)
        self.assertIsNone(request['preview_digest'])


class AdminKeyRotationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(admin_routes, _access=None, _access_key_path=None))

    def test_rotating_key_replaces_contents_and_invalidates_previous_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'admin_buff.key'
            admin_routes.enable(path, initialize_database=False, rotate=True)
            old = path.read_text(encoding='ascii').strip()
            cookie, _ = admin_routes._access.unlock(old)

            admin_routes.enable(path, initialize_database=False, rotate=True)
            new = path.read_text(encoding='ascii').strip()
            self.assertRegex(new, r'^[0-9a-f]{64}$')
            self.assertNotEqual(old, new)
            self.assertIsNone(admin_routes._access.session(cookie))
            with self.assertRaises(admin_routes.AdminError):
                admin_routes._access.unlock(old)
            self.assertIsNotNone(admin_routes._access.unlock(new)[0])

    def test_running_admin_accepts_new_key_after_another_launcher_rotates_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'admin_buff.key'
            server, _ = admin_control_server.create_admin_server(admin_key_path=path, admin_backend=object())
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                origin = f'http://127.0.0.1:{server.server_port}'
                opener = build_opener(ProxyHandler({}))

                def session(*, secret=None, cookie=None):
                    headers = {'Origin': origin, 'Content-Type': 'application/json'}
                    if cookie:
                        headers['Cookie'] = cookie
                    data = json.dumps({'secret': secret}).encode() if secret is not None else None
                    return opener.open(Request(origin + '/api/admin/session', data=data, headers=headers), timeout=3)

                old = path.read_text(encoding='ascii').strip()
                with session(secret=old) as response:
                    cookie = response.headers['Set-Cookie'].split(';', 1)[0]
                    self.assertTrue(json.load(response)['authenticated'])

                admin_routes._replace_key(path)
                with session(cookie=cookie) as response:
                    self.assertFalse(json.load(response)['authenticated'])
                with self.assertRaises(HTTPError) as error:
                    session(secret=old)
                self.assertEqual(error.exception.code, 401)
                error.exception.close()
                with session(secret=path.read_text(encoding='ascii').strip()) as response:
                    self.assertTrue(json.load(response)['authenticated'])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == '__main__':
    unittest.main()
