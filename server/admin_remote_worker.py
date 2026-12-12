"""Serve one authenticated Incus/SSH admin request as the dedicated operator."""
from contextlib import redirect_stdout
import hashlib
import hmac
import json
import os
from pathlib import Path
import pwd
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))


class SignedPreview:
    def __init__(self, key, proof, actor):
        self.secret_hash = hmac.digest(key, b'bangbang-admin-account-fingerprint-v1', 'sha256')
        self.signing_key = hmac.digest(key, b'bangbang-admin-server-preview-v1', 'sha256')
        self.proof = proof
        self.preview = None
        self.actor = actor

    def _signature(self, message):
        return hmac.new(self.signing_key, f'{self.actor}:{message}'.encode(), hashlib.sha256).hexdigest()

    def prove(self, session, digest):
        expires = int(time.time()) + 180
        message = f'{expires}:{digest}'
        self.preview = f'{message}:{self._signature(message)}'
        return None, None

    def check_proof(self, session, marker, digest):
        if marker != 'confirmed' or not isinstance(self.proof, str):
            return False
        try:
            expires, supplied, signature = self.proof.split(':')
            return (time.time() < int(expires) and hmac.compare_digest(supplied, digest) and
                    hmac.compare_digest(signature, self._signature(f'{expires}:{supplied}')))
        except (ValueError, TypeError):
            return False


def run():
    if pwd.getpwuid(os.geteuid()).pw_name != 'bangbang-vie-admin':
        raise PermissionError('Remote admin requires the dedicated operator identity')
    os.umask(0o077)
    config = Path('/etc/bangbang-vie/admin-runtime.json')
    options = json.loads(config.read_text(encoding='utf-8'))
    actor = options.pop('actor')
    if config.stat().st_uid != 0 or config.stat().st_mode & 0o022 or not isinstance(actor, str) or not actor:
        raise PermissionError('Invalid remote admin configuration')
    os.environ.update(options)
    key = Path(os.environ['BB_ACCESS_KEY_SECRET_FILE']).read_bytes()
    if len(key) != 32:
        raise ValueError('Invalid game access-key secret')
    raw = sys.stdin.buffer.read(131073)
    if len(raw) > 131072:
        return 413, {'ok': False, 'message': 'Yêu cầu quản trị quá lớn.'}, None
    request = json.loads(raw)['request']
    access = SignedPreview(key, request.get('preview_digest'), actor)
    from bangbang.persistence import storage
    if request == {'health': True}:
        with storage.connection() as db:
            db.execute('SELECT 1 FROM users LIMIT 1').fetchone()
        return 200, {'ok': True}, None
    method, target, body = request.get('method'), request.get('target'), request.get('body')
    if (method not in ('GET', 'POST') or not isinstance(target, str) or
            not target.startswith('/api/admin/') or not isinstance(body, dict)):
        return 400, {'ok': False, 'message': 'Yêu cầu quản trị không hợp lệ.'}, None
    from bangbang.network.admin_operations import perform
    status, result = perform(method, target, body, access, None)
    return status, result, access.preview


if __name__ == '__main__':
    with redirect_stdout(sys.stderr):
        response = run()
    print(json.dumps(response, ensure_ascii=False))
