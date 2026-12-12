"""Open the Windows admin dashboard and manage the live game through SSH."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

from bangbang.network import admin_control_server
from bangbang.network.admin_operations import AdminError
from bangbang.network.admin_ssh import SSHAdmin


def main(argv: list[str]) -> int:
    if argv[:1] == ['--local']:
        return admin_control_server.main(argv[1:], rotate_admin_key=True)
    config_path = ROOT / 'config' / 'admin_remote.json'
    if argv[:1] == ['--config'] and len(argv) >= 2:
        config_path = Path(argv[1])
        argv = argv[2:]
    if set(argv) - {'--no-browser', '--check', '--stop'}:
        raise RuntimeError('Dùng run_admin.bat [--no-browser | --check | --stop | --local ...].')

    config = json.loads(config_path.read_text(encoding='utf-8'))
    port = int(config['local_admin_port'])
    container = config.get('container', 'bangbang')
    private_dir = Path(os.environ['LOCALAPPDATA']) / ('BangBangVIE-Admin' if container == 'bangbang'
                                                     else f'BangBangVIE-Admin-{port}')
    if '--stop' in argv:
        private_dir.mkdir(mode=0o700, exist_ok=True)
        return admin_control_server.stop_running_admin(private_dir)
    root = config.get('root', '/opt/bangbang-vie')
    backend = SSHAdmin(config['ssh_target'], container=container, root=root,
                       python=config.get('python', root + '/account-env/bin/python'))
    if '--check' in argv:
        if not backend.check():
            raise RuntimeError('Không đọc được dữ liệu Bang Bang VIE qua SSH.')
        print(f'SSH và cơ sở dữ liệu Bang Bang VIE sẵn sàng. Web Admin local: http://127.0.0.1:{port}/admin/buff/')
        return 0
    os.environ['BB_COOKIE_PREFIX'] = f'bb_vie_remote_{port}_'
    key_args = [] if container == 'bangbang' else ['--admin-key', str(private_dir / 'admin_buff.key')]
    if key_args:
        private_dir.mkdir(mode=0o700, exist_ok=True)
    return admin_control_server.main([
        '--port', str(port), '--state-dir', str(private_dir), *key_args, *argv,
    ], admin_backend=backend, rotate_admin_key=True)


if __name__ == '__main__':
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(0)
    except (AdminError, OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
