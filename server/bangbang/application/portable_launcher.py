"""Portable entry point. Run with the bundled interpreter; no global Python/pip."""
from __future__ import annotations
import argparse
import contextlib
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from urllib.request import Request, urlopen, build_opener, ProxyHandler

from bangbang.application.paths import ADMIN_KEY, ROOT
sys.path.insert(0, str(ROOT / 'server'))

def available_port(start):
    for port in range(start, start + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name == 'nt':
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('Không tìm được cổng local còn trống. Đóng server cũ rồi thử lại.')

def health(url, instance):
    if not url.startswith('http://127.0.0.1:'):
        return False
    try:
        with build_opener(ProxyHandler({})).open(url + '/health', timeout=1) as response:
            data = json.load(response)
        return data.get('ok') is True and data.get('instance') == instance
    except (OSError, ValueError):
        return False

def open_pages(url, game_only=False, admin_only=False):
    if admin_only:
        routes = ('/admin/buff/',)
    elif game_only:
        routes = ('/html5/',)
    else:
        routes = ('/html5/', '/admin/buff/')
    for route in routes:
        try:
            webbrowser.open(url + route, new=2)
        except OSError:
            print('Mở trình duyệt tại:', url + route, flush=True)

@contextlib.contextmanager
def project_lock(directory):
    import msvcrt
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / 'server.lock', 'a+b') as handle:
        if handle.tell() == 0:
            handle.write(b'0'); handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _lock_is_free(directory: Path) -> bool:
    with project_lock(directory) as acquired:
        return bool(acquired)


def _is_bangbang_pid(pid: int) -> bool:
    if os.name != 'nt' or pid <= 0:
        return False
    proc = subprocess.run(
        ['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'],
        capture_output=True, text=True, timeout=5,
    )
    if proc.returncode != 0:
        return False
    first_line = (proc.stdout or '').strip().splitlines()[0:1]
    return bool(first_line and 'python.exe' in first_line[0].lower())


def _launcher_ps_filter(exclude_pid: int) -> str:
    root_prefix = (str(ROOT.resolve()).rstrip('\\/') + os.sep).replace("'", "''")
    return (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" "
        "| Where-Object { $_.CommandLine -like '*portable_launcher.py*' "
        f"-and $_.CommandLine -like '*{root_prefix}*' -and $_.CommandLine -notlike '*--stop*' "
        f"-and $_.ProcessId -ne {exclude_pid} }} "
        "| Select-Object -ExpandProperty ProcessId"
    )


def _find_launcher_pids(exclude_pid: int) -> list[int]:
    if os.name != 'nt':
        return []
    ps_cmd = _launcher_ps_filter(exclude_pid)
    proc = subprocess.run(
        ['powershell', '-NoProfile', '-Command', ps_cmd],
        capture_output=True, text=True, timeout=10,
    )
    pids = []
    for line in (proc.stdout or '').splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids


def stop_running_server(state_dir: Path) -> int:
    state_dir = state_dir.resolve()
    ready_file = state_dir / 'ready.json'
    info = {}
    if ready_file.is_file():
        try:
            info = json.loads(ready_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            info = {}

    if not info and _lock_is_free(state_dir):
        ready_file.unlink(missing_ok=True)
        print('Server BangBang hiện không chạy.', flush=True)
        return 0

    url = str(info.get('url') or '')
    instance = str(info.get('instance') or '')
    pid = info.get('pid')

    if url.startswith('http://127.0.0.1:') and instance:
        try:
            req = Request(
                url + '/__local_stop',
                data=json.dumps({'instance': instance}).encode('utf-8'),
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            with build_opener(ProxyHandler({})).open(req, timeout=2):
                pass
        except OSError:
            pass
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if _lock_is_free(state_dir):
                ready_file.unlink(missing_ok=True)
                print('Đã dừng server BangBang.', flush=True)
                return 0
            time.sleep(0.2)

    killed_pid = None
    if isinstance(pid, int) and pid != os.getpid() and _is_bangbang_pid(pid):
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                       capture_output=True, text=True, timeout=10)
        killed_pid = pid
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if _lock_is_free(state_dir):
                break
            time.sleep(0.2)

    if not _lock_is_free(state_dir):
        for candidate_pid in _find_launcher_pids(os.getpid()):
            subprocess.run(['taskkill', '/PID', str(candidate_pid), '/T', '/F'],
                           capture_output=True, text=True, timeout=10)
            killed_pid = candidate_pid
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if _lock_is_free(state_dir):
                break
            time.sleep(0.2)

    if _lock_is_free(state_dir):
        ready_file.unlink(missing_ok=True)
        if killed_pid:
            print(f'Đã dừng server BangBang (PID {killed_pid}).', flush=True)
        else:
            print('Đã dừng server BangBang.', flush=True)
        return 0

    print('Không thể dừng server BangBang đang giữ lock. Hãy đóng cửa sổ server hoặc kiểm tra Task Manager.',
          file=sys.stderr, flush=True)
    return 1


def _quick_check_uri(uri: str) -> str:
    db = sqlite3.connect(uri, uri=True)
    try:
        return db.execute('PRAGMA quick_check').fetchone()[0]
    finally:
        db.close()


def check_database_readonly(database: Path) -> str:
    """Run read-only PRAGMA quick_check, falling back to immutable=1 for WAL sidecars."""
    base_uri = database.as_uri()
    try:
        result = _quick_check_uri(base_uri + '?mode=ro')
    except sqlite3.OperationalError:
        result = _quick_check_uri(base_uri + '?mode=ro&immutable=1')
    if result != 'ok':
        raise RuntimeError('Database không vượt qua kiểm tra toàn vẹn.')
    return result


def apply_local_roster(database: Path):
    """Opt in on the Windows portable save before storage and gameplay cache the roster."""
    if (os.name != 'nt' or database != (ROOT / 'data/bangbang.sqlite3').resolve()
            or 'BB_POSTGRES_DSN' in os.environ or 'BB_POSTGRES_DSN_FILE' in os.environ):
        return
    config = ROOT / 'runtime/local_roster.json'
    if not config.is_file():
        return
    enabled = json.loads(config.read_text(encoding='utf-8-sig'))['enabledTankIds']
    if not isinstance(enabled, list) or any(type(tid) is not int for tid in enabled):
        raise ValueError('enabledTankIds phải là danh sách mã tank.')
    from bangbang.persistence import roster_policy
    for tid in enabled:
        roster_policy.RETIRED_TANK_METADATA.pop(tid, None)
    roster_policy.RETIRED_TANKS = roster_policy.RETIRED_TANKS.difference(enabled)


def main():
    parser = argparse.ArgumentParser(description='BangBang portable')
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--game-only', action='store_true')
    parser.add_argument('--admin-only', action='store_true',
                        help='Chỉ mở trang Web Admin (/admin/buff/) khi sẵn sàng')
    parser.add_argument('--enable-admin-buff', action='store_true',
                        help='Bật web buff /admin/buff/ kèm khóa quản trị cho phiên offline')
    parser.add_argument('--require-access-key', action='store_true',
                        help='Bật cổng Access Key 1:1 cho chế độ online')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--stop', action='store_true', help='Dừng server BangBang đang chạy')
    parser.add_argument('--all', action='store_true', help='Dùng cùng --stop để dừng cả Web Admin Control')
    parser.add_argument('--auto-login-user', default=None,
                        help='Tài khoản tự động vào sảnh khi chạy local')
    parser.add_argument('--require-login', action='store_true',
                        help='Hiển thị màn hình đăng nhập thay vì tự động vào sảnh')
    parser.add_argument('--port', type=int, default=0,
                        help='Cổng HTTP ưu tiên (mặc định theo server_profile.json)')
    parser.add_argument('--native-port', type=int, default=0,
                        help='Cổng game TCP ưu tiên (mặc định theo server_profile.json)')
    # Development checks use a copied DB and separate state/key; never reset saves.
    parser.add_argument('--database', type=Path, default=ROOT / 'data/bangbang.sqlite3')
    parser.add_argument('--state-dir', type=Path, default=ROOT / 'runtime/state')
    parser.add_argument('--admin-key', type=Path, default=ADMIN_KEY)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.stop:
        rc = stop_running_server(args.state_dir)
        if args.all:
            from bangbang.network.admin_control_server import stop_running_admin
            rc_admin = stop_running_admin(args.state_dir)
            return rc or rc_admin
        return rc
    if os.name != 'nt' or sys.maxsize < 2**32:
        raise RuntimeError('Gói portable này dành cho Windows 64-bit.')
    if sys.version_info[:3] != (3, 13, 15):
        raise RuntimeError('Hãy chạy run.bat để dùng đúng Python đi kèm.')
    database = args.database.resolve()
    if not database.is_file():
        raise RuntimeError('Thiếu database mẫu. Giải nén đầy đủ gói game; không tự tạo hoặc ghi đè save.')
    os.environ['BB_DATABASE'] = str(database)
    os.environ['BB_ACCELERATION'] = 'auto'
    from bangbang.native.accel import initialize, status
    initialize()
    if args.check:
        check_database_readonly(database)
        print(json.dumps({'python': platform.python_version(), 'database': 'ok', 'combat': status()}, ensure_ascii=False))
        return 0
    apply_local_roster(database)
    if args.admin_only and not args.game_only:
        from bangbang.network import admin_control_server
        admin_argv = [
            '--database', str(database),
            '--state-dir', str(args.state_dir.resolve()),
            '--admin-key', str(args.admin_key.resolve()),
        ]
        if args.no_browser:
            admin_argv.append('--no-browser')
        return admin_control_server.main(admin_argv)
    args.state_dir = args.state_dir.resolve()
    from bangbang.services.game_server_controller import cookie_prefix, load_server_profile
    profile = load_server_profile(ROOT)
    os.environ.setdefault('BB_COOKIE_PREFIX', cookie_prefix(ROOT))
    ready_file = args.state_dir / 'ready.json'
    with project_lock(args.state_dir) as acquired:
        if not acquired:
            try:
                existing = json.loads(ready_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise RuntimeError('Server đang khởi động. Chờ một lát, không cần bấm nhiều lần.')
            if health(existing['url'], existing['instance']):
                print('Server đã chạy:', existing['url'])
                if not args.no_browser:
                    open_pages(existing['url'], game_only=args.game_only, admin_only=args.admin_only)
                return 0
            raise RuntimeError('Bản game này đang chạy hoặc đang khởi động. Xem cửa sổ server đã mở.')
        base_http = int(args.port) if args.port > 0 else int(profile.get('http_port') or 19083)
        base_native = int(args.native_port) if args.native_port > 0 else int(profile.get('native_port') or 49119)
        http_port, native_port = available_port(base_http), available_port(base_native)
        instance = uuid.uuid4().hex
        os.environ['BB_LAUNCH_ID'] = instance
        base = f'http://127.0.0.1:{http_port}'
        ready = threading.Event(); stopping = threading.Event()
        use_key = bool(args.require_access_key or profile.get('require_access_key'))
        use_login = bool(args.require_login or profile.get('require_login'))
        enable_admin = bool(args.enable_admin_buff or (not args.game_only and profile.get('mode') != 'offline'))
        mode_label = 'ONLINE (Access Key 1:1)' if use_key else 'OFFLINE (Local / Dev)'
        print(f"{profile.get('name', 'BANG BANG')} — {mode_label}", flush=True)
        print('Đang khởi động. Giữ cửa sổ này trong khi chơi.', flush=True)
        print('Game:', base + '/html5/', flush=True)
        if enable_admin:
            print('Web buff:', base + '/admin/buff/', flush=True)
            print('Khóa mở web buff:', args.admin_key.resolve(), flush=True)
        print('Ghi log mặc định TẮT. Có thể bật/tắt trong trang quản trị.', flush=True)
        print('Thoát game về sảnh rồi nhấn Ctrl+C tại đây để dừng.', flush=True)
        def when_ready():
            for _ in range(180):
                if stopping.wait(.5):
                    return
                if not health(base, instance):
                    continue
                ready_file.write_text(json.dumps(dict(url=base, instance=instance, pid=os.getpid(), native_port=native_port)), encoding='utf-8')
                ready.set()
                print('SẴN SÀNG — đóng cửa sổ này sẽ dừng server.', flush=True)
                if not args.no_browser:
                    open_pages(base, game_only=args.game_only or not enable_admin, admin_only=args.admin_only)
                return
            print('Chưa sẵn sàng sau 90 giây. Xem lỗi ở cửa sổ này; chưa tự mở trình duyệt.', flush=True)
        worker = threading.Thread(target=when_ready, daemon=True)
        worker.start()
        from bangbang.network import http_server as app
        argv = [str(ROOT / 'server/app.py'), '--bind', '127.0.0.1', '--port', str(http_port),
                '--html5-local', '--native-port', str(native_port), '--log-level', 'WARNING']
        if enable_admin:
            argv.extend(['--enable-admin-buff', '--admin-key-file', str(args.admin_key.resolve())])
        if use_key:
            argv.append('--require-access-key')
        auto_user = (args.auto_login_user if args.auto_login_user is not None else str(profile.get('auto_login_user') or 'html5_m5_xayda')).strip()
        if not use_key and not use_login and auto_user:
            argv.extend(['--auto-login-user', auto_user])
            print(f'Tự động vào sảnh với tài khoản: {auto_user} (dùng --require-login để bật lại đăng nhập).', flush=True)
        sys.argv = argv
        try:
            app.main()
        finally:
            stopping.set();worker.join(timeout=2)
            ready_file.unlink(missing_ok=True)
        return 0 if ready.is_set() else 1

def run_cli():
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('\nĐã dừng server.')
    except Exception as exc:
        print('\nKHÔNG KHỞI ĐỘNG ĐƯỢC:', exc, file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    run_cli()
