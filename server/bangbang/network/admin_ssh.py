"""Run VIE game operations through SSH without a remote admin listener."""
from __future__ import annotations

from contextlib import nullcontext
import json
import shlex
import subprocess
import threading

from bangbang.network.admin_operations import AdminError


class SSHAdmin:
    def __init__(self, target: str, *, container='bangbang', root='/opt/bangbang-vie',
                 python='/opt/bangbang-vie/account-env/bin/python'):
        remote = shlex.join([
            'incus', 'exec', container, '--mode=non-interactive', '--cwd', root, '--',
            '/usr/sbin/runuser', '-u', 'bangbang-vie-admin', '--',
            python, '-I', '-B', '-X', 'utf8', root + '/server/admin_remote_worker.py',
        ])
        self.command = [
            'ssh', '-T', '-a', '-x', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'ClearAllForwardings=yes',
            '--', target, remote,
        ]
        self.mutation_lock = threading.Lock()
        self.requests = threading.BoundedSemaphore(4)

    def _request(self, request: dict) -> tuple[int, dict, str | None]:
        message = json.dumps({'request': request}, ensure_ascii=True)
        if not self.requests.acquire(blocking=False):
            raise AdminError(429, 'ssh_busy', 'Đang xử lý yêu cầu quản trị. Hãy thử lại sau.')
        try:
            lock = self.mutation_lock if request.get('method') == 'POST' else nullcontext()
            with lock:
                process = subprocess.run(self.command, input=message, capture_output=True,
                                         encoding='utf-8', timeout=55, check=True)
            status, result, preview = json.loads(process.stdout)
            if (type(status) is not int or not 200 <= status <= 599 or not isinstance(result, dict)
                    or (preview is not None and not isinstance(preview, str))):
                raise ValueError('Invalid SSH response')
            return status, result, preview
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise AdminError(502, 'ssh_unavailable',
                             'Không nhận được kết quả qua SSH. Kiểm tra kết nối và biên nhận trước khi thử lại.') from exc
        finally:
            self.requests.release()

    def check(self) -> bool:
        status, result, _ = self._request({'health': True})
        return status == 200 and result.get('ok') is True

    def __call__(self, method, target, body, access, session):
        proof = access.preview_proof(session, body.get('preview_token'))
        remote_body = dict(body)
        if 'preview_token' in remote_body:
            remote_body['preview_token'] = 'confirmed' if proof else None
        status, result, preview = self._request({
            'method': method,
            'target': target,
            'body': remote_body,
            'preview_digest': proof['payload_hash'] if proof else None,
            'preview_until': proof['expires_at'] if proof else 0,
        })
        if status == 200 and result.get('ok') and preview is not None:
            result['preview_token'], result['expires_at'] = access.prove(session, preview)
        return status, result
