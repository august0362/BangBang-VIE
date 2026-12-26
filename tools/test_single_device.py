"""Đăng nhập ở thiết bị mới đẩy thiết bị cũ của cùng tài khoản ra.

Chạy server thật trên cổng tạm với bản chép của database, không ghi vào dữ liệu thật.
"""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import random
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from b5_active_combat import Player, Scenario  # noqa: E402

PASSWORD = 'Test-account-2468'
MESSAGE = 'Tài khoản vừa đăng nhập ở thiết bị khác.'
# Máy dev thường thiếu argon2. Bản giả chỉ băm mật khẩu test trong tiến trình server tạm này.
SERVER = '''
import sys, types
sys.path.insert(0, sys.argv.pop(1))
try:
    import argon2
except ImportError:
    import hashlib
    class PasswordHasher:
        def __init__(self, **_): pass
        def hash(self, text): return '$argon2id$' + hashlib.sha256(text.encode()).hexdigest()
        def verify(self, saved, text):
            if saved != self.hash(text): raise VerificationError
            return True
        def check_needs_rehash(self, saved): return False
    class VerificationError(Exception): pass
    fake = sys.modules['argon2'] = types.ModuleType('argon2')
    fake.PasswordHasher = PasswordHasher
    fake.exceptions = sys.modules['argon2.exceptions'] = types.ModuleType('argon2.exceptions')
    fake.exceptions.VerificationError = VerificationError
from bangbang.network.http_server import main
main()
'''


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class Browser:
    """Một trình duyệt: giữ cookie riêng, không tự đi theo chuyển hướng."""
    def __init__(self, port):
        self.port, self.cookie = port, ''

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        try:
            conn.request(method, path, json.dumps(body or {}) if method == 'POST' else None,
                         {'Content-Type': 'application/json', 'Cookie': self.cookie})
            response = conn.getresponse()
            raw = response.read()
            if response.getheader('Set-Cookie'):
                self.cookie = response.getheader('Set-Cookie').split(';')[0]
            return response, raw
        finally:
            conn.close()

    def post(self, path, **body):
        return json.loads(self.request('POST', path, body)[1])

    def login(self, name):
        result = self.post('/api/login', username=name, password=PASSWORD)
        assert result['success'], result
        assert 'replaced' not in result and 'cookie' not in result
        return result

    def play(self, name):
        """Mở kết nối game như client: /api/session, AUTH rồi GATE."""
        assert self.post('/api/bots/get')['success']  # tạo nhân vật nếu tài khoản mới
        with closing(sqlite3.connect(self.database, timeout=10)) as db:
            ident, = db.execute('SELECT profile_id FROM characters WHERE username=?', (name,)).fetchone()
        session = self.post('/api/session')
        assert session['success'], session
        player = Player(0, dict(username=name, profile_id=ident, char_uuid=f'multiplayer-char-{ident}',
                                cookie=self.cookie, login_token=session['loginToken']),
                        '127.0.0.1', self.port, random.Random(1))
        player.auth_and_gate()
        player.fire('asset_hello', protocol=1)
        assert player.status(timeout=20)['ok']
        return player


def closed_within(player, seconds):
    deadline = time.monotonic() + seconds
    while player.connected and time.monotonic() < deadline:
        time.sleep(.02)
    return not player.connected


class ServerCase(unittest.TestCase):
    ENV, ARGS = {}, ()

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.database = Path(tmp.name) / 'copy.sqlite3'
        shutil.copyfile(os.environ.get('BB_DATABASE') or ROOT / 'data/bangbang.sqlite3', cls.database)
        env = {key: value for key, value in os.environ.items() if not key.startswith('BB_')}
        env.update(cls.ENV, BB_DATABASE=str(cls.database), PYTHONDONTWRITEBYTECODE='1')
        cls.port = free_port()
        cls.log = Path(tmp.name) / 'server.log'
        with cls.log.open('wb') as output:
            server = subprocess.Popen(
                [sys.executable, '-X', 'utf8', '-c', SERVER, str(ROOT / 'server'), '--html5-local',
                 '--bind', '127.0.0.1', '--port', str(cls.port), '--native-port', str(free_port()),
                 '--log-level', 'INFO', *cls.ARGS],
                cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
        cls.addClassCleanup(server.wait)
        cls.addClassCleanup(server.kill)
        deadline = time.monotonic() + 90
        while True:
            try:
                if cls.browser().request('GET', '/health')[0].status == 200:
                    return
            except OSError:
                pass
            if server.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('server tạm không chạy:\n' + cls.log.read_text('utf-8', 'replace')[-3000:])
            time.sleep(.2)

    @classmethod
    def browser(cls):
        browser = Browser(cls.port)
        browser.database = cls.database
        return browser

    def play(self, browser, name):
        player = browser.play(name)
        self.addCleanup(player.close)
        return player


class SingleDeviceTest(ServerCase):
    ENV = dict(BB_ACCOUNT_AUTH='1', BB_ACCOUNT_PASSWORD_SIGNUP='1')

    def register(self, name):
        result = self.browser().post('/api/auth/register', username=name, displayName=name, password=PASSWORD)
        self.assertTrue(result['success'], result)

    def open(self, name):
        browser = self.browser()
        browser.login(name)
        return browser, self.play(browser, name)

    def assert_replaced(self, browser):
        session = browser.post('/api/session')
        self.assertFalse(session['success'])
        self.assertEqual((session.get('replaced'), session.get('message')), (True, MESSAGE))
        response, _ = browser.request('GET', '/html5/')
        self.assertEqual((response.status, response.getheader('Location')), (302, 'account.html#replaced'))

    def test_new_device_kicks_only_the_old_device_of_that_account(self):
        self.register('kick_a')
        self.register('kick_b')
        old, old_game = self.open('kick_a')
        other, other_game = self.open('kick_b')
        new = self.browser()
        new.login('kick_a')
        self.assertTrue(closed_within(old_game, 2))
        new_game = self.play(new, 'kick_a')
        for _ in range(3):  # client cũ thử nối lại: bị từ chối, không đẩy ngược thiết bị mới
            self.assert_replaced(old)
            with self.assertRaises(ConnectionError):
                old_game.connect_gate()
        self.assertTrue(new_game.status()['ok'])
        self.assertTrue(other_game.status()['ok'])
        self.assertTrue(other.post('/api/session')['success'])
        # Người dùng đăng nhập lại ở máy cũ thì máy cũ thành thiết bị mới nhất.
        old.login('kick_a')
        self.assertTrue(closed_within(new_game, 2))
        self.assert_replaced(new)
        self.assertTrue(self.play(old, 'kick_a').status()['ok'])
        self.assertTrue(other_game.status()['ok'])
        log = self.log.read_text('utf-8', 'replace')
        for secret in (PASSWORD, *(b.cookie.split('=')[1] for b in (old, new, other))):
            self.assertNotIn(secret, log)

    def test_same_browser_is_not_a_new_device(self):
        self.register('kick_same')
        browser, game = self.open('kick_same')
        self.assertTrue(browser.post('/api/session')['success'])
        self.assertEqual(browser.request('GET', '/html5/')[0].status, 200)
        first_cookie = browser.cookie
        browser.login('kick_same')  # tab thứ hai của cùng trình duyệt
        self.assertNotEqual(browser.cookie, first_cookie)
        time.sleep(.5)
        self.assertTrue(game.status()['ok'])
        game.close()
        time.sleep(.5)
        self.assertTrue(self.play(browser, 'kick_same').status()['ok'])
        # Thiết bị khác đăng nhập thì cả hai cookie của trình duyệt cũ đều hết hiệu lực.
        self.browser().login('kick_same')
        self.assert_replaced(browser)
        browser.cookie = first_cookie
        self.assert_replaced(browser)

    def test_simultaneous_logins_leave_exactly_one_device(self):
        self.register('kick_race')
        browsers = [self.browser() for _ in range(5)]
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda browser: browser.login('kick_race'), browsers))
        self.assertEqual(sum(b.post('/api/session')['success'] for b in browsers), 1)

    def test_new_device_takes_over_a_running_battle(self):
        self.register('kick_fight')
        self.register('kick_rival')
        old, old_game = self.open('kick_fight')
        _, rival_game = self.open('kick_rival')
        rival_game.index = 1
        fight = Scenario(Namespace(host='127.0.0.1', port=self.port, metrics_port=0, seed=1, team_size=1, mode='pk_robo'))
        fight.room_members = {}
        fight.setup_room([old_game, rival_game])
        scene = old_game.scene_id
        self.assertTrue(scene)
        new = self.browser()
        new.login('kick_fight')
        self.assertTrue(closed_within(old_game, 2))
        self.assert_replaced(old)
        game = self.play(new, 'kick_fight')
        deadline = time.monotonic() + 10
        while not game.started and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertEqual(game.scene_id, scene)
        self.assertEqual(game.status()['room']['phase'], 'battle')
        self.assertTrue(rival_game.status()['ok'])


class LocalAutoLoginTest(ServerCase):
    ENV = dict(BB_ACCOUNT_AUTH='0')
    ARGS = ('--auto-login-user', 'admin')

    def test_local_mode_still_allows_several_browsers(self):
        first, second = self.browser(), self.browser()
        self.assertTrue(first.post('/api/session')['success'])
        self.assertTrue(second.post('/api/session')['success'])
        self.assertTrue(first.post('/api/session')['success'])
        for browser in (first, second):
            browser.login('kick_local')
        self.assertTrue(first.post('/api/session')['success'])
        self.assertEqual(first.request('GET', '/html5/')[0].status, 200)


if __name__ == '__main__':
    unittest.main()
