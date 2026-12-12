"""Standalone loopback-only Bang Bang Admin Control HTTP server.

Runs independently of the Game Server so administrators can view analytics,
manage accounts/keys, send rewards, and start/stop or toggle maintenance on the
Game Server even while the Game Server is offline.
"""
from __future__ import annotations

import argparse
import contextlib
import hmac
import json
import os
import posixpath
import socket
import sys
import threading
import time
import uuid
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import ProxyHandler, Request, build_opener

from bangbang.application.logging_config import get_logger
from bangbang.application.paths import (
    ADMIN_KEY,
    ADMIN_WEB_DIR,
    CLIENT_DIST_DIR,
    HTML5_ASSETS_DIR,
    REZ_DIR,
    ROOT,
    SERVER_DIR,
)

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from bangbang.network import admin_routes
from bangbang.persistence import storage
from bangbang.services import server_telemetry

log = get_logger('admin_control')
_ALLOWED_IMG_EXTS = frozenset({'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'})


def _resolve_under(base: Path, rel: str) -> Path | None:
    base_resolved = base.resolve()
    cleaned = posixpath.normpath('/' + rel.lstrip('/')).lstrip('/')
    if not cleaned or cleaned == '.':
        return base_resolved
    candidate = (base_resolved / cleaned).resolve()
    try:
        candidate.relative_to(base_resolved)
    except ValueError:
        return None
    return candidate


@contextlib.contextmanager
def admin_lock(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    lock_file = directory / 'admin.lock'
    if os.name == 'nt':
        import msvcrt
        with open(lock_file, 'a+b') as handle:
            if handle.tell() == 0:
                handle.write(b'0')
                handle.flush()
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
    else:
        import fcntl
        with open(lock_file, 'a+b') as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                yield False
                return
            try:
                yield True
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _admin_lock_is_free(directory: Path) -> bool:
    with admin_lock(directory) as acquired:
        return bool(acquired)


def available_admin_port(start: int = 19100) -> int:
    for port in range(start, start + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name == 'nt':
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('Không tìm được cổng local còn trống cho Admin Control.')


def admin_health(url: str, instance: str) -> bool:
    if not url.startswith('http://127.0.0.1:'):
        return False
    try:
        with build_opener(ProxyHandler({})).open(url + '/health', timeout=1) as resp:
            data = json.load(resp)
        return data.get('ok') is True and data.get('service') == 'bangbang-admin' and data.get('instance') == instance
    except (OSError, ValueError):
        return False


def stop_running_admin(state_dir: Path) -> int:
    state_dir = state_dir.resolve()
    ready_file = state_dir / 'admin_ready.json'
    info = {}
    if ready_file.is_file():
        try:
            info = json.loads(ready_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            info = {}

    if not info and _admin_lock_is_free(state_dir):
        ready_file.unlink(missing_ok=True)
        print('Web Admin Control hiện không chạy.', flush=True)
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
            if _admin_lock_is_free(state_dir):
                ready_file.unlink(missing_ok=True)
                print('Đã dừng Web Admin Control.', flush=True)
                return 0
            time.sleep(0.2)

    if os.name == 'nt' and isinstance(pid, int) and pid != os.getpid():
        import subprocess
        from bangbang.application.portable_launcher import _is_bangbang_pid
        if _is_bangbang_pid(pid):
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                           capture_output=True, text=True, timeout=10)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if _admin_lock_is_free(state_dir):
                    ready_file.unlink(missing_ok=True)
                    print(f'Đã dừng Web Admin Control (PID {pid}).', flush=True)
                    return 0
                time.sleep(0.2)

    if _admin_lock_is_free(state_dir):
        ready_file.unlink(missing_ok=True)
        print('Đã dừng Web Admin Control.', flush=True)
        return 0

    print('Không thể dừng Web Admin Control.', file=sys.stderr, flush=True)
    return 1


class AdminHandler(SimpleHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def __init__(self, *args, **kwargs):
        self._body_drained = False
        super().__init__(*args, directory=str(ADMIN_WEB_DIR), **kwargs)

    def translate_path(self, path: str) -> str:
        clean_path = unquote(urlparse(path).path)
        if clean_path == '/admin' or clean_path.startswith('/admin/'):
            rel = clean_path[6:].lstrip('/') if len(clean_path) > 6 else ''
            cand = _resolve_under(ADMIN_WEB_DIR, rel)
            if cand is not None:
                return str(cand)
        return str((ADMIN_WEB_DIR / '__not_found__').resolve())

    def end_headers(self) -> None:
        path = urlparse(getattr(self, 'path', '')).path
        if admin_routes.page_path(path):
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header(
                'Content-Security-Policy',
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
                "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                "base-uri 'none'; form-action 'self'",
            )
        super().end_headers()

    def log_message(self, fmt: str, *args) -> None:
        log.info('[admin-http] ' + fmt, *args)

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=UTF-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _drain_body(self) -> None:
        if self._body_drained:
            return
        self._body_drained = True
        raw_len = self.headers.get('Content-Length')
        if not raw_len or not raw_len.isdecimal():
            return
        remaining = min(int(raw_len), 1024 * 1024)
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)

    def _read_json(self) -> dict:
        if self._body_drained:
            return {}
        raw_len = self.headers.get('Content-Length') or '0'
        self._body_drained = True
        if not raw_len.isdecimal() or not 0 < int(raw_len) <= 65536:
            return {}
        raw = self.rfile.read(int(raw_len))
        try:
            obj = json.loads(raw.decode('utf-8'))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _serve_readonly_image(self, target: Path | None, *, head_only: bool = False) -> None:
        if target is None or not target.is_file() or target.suffix.lower() not in _ALLOWED_IMG_EXTS:
            self.send_error(404)
            return
        try:
            data = b'' if head_only else target.read_bytes()
            st = target.stat()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', self.guess_type(str(target)))
        self.send_header('Cache-Control', 'public, max-age=3600')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(st.st_size))
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def _resolve_image_route(self, path: str) -> Path | None:
        if path.startswith('/rez/'):
            return _resolve_under(REZ_DIR, unquote(path[len('/rez/'):]))
        if path.startswith('/html5/assets'):
            rel = unquote(path[len('/html5/'):])
            cand = _resolve_under(CLIENT_DIST_DIR, rel)
            if cand is not None and cand.is_file():
                return cand
            return _resolve_under(HTML5_ASSETS_DIR, rel)
        if path.startswith('/organized-assets/'):
            from bangbang.gameplay.tanks.semantic_assets import resolve_organized_asset_path
            return resolve_organized_asset_path(unquote(path[len('/organized-assets/'):]))
        if path.startswith('/custom-tanks/'):
            parts = [p for p in unquote(path[len('/custom-tanks/'):]).split('/') if p]
            if len(parts) == 3 and parts[1] == 'assets' and not any(p in ('.', '..') or '\\' in p for p in parts):
                from bangbang.gameplay.tanks.registry import REGISTRY
                defn = next((d for d in REGISTRY.custom_definitions() if d.slug == parts[0] and d.package_dir), None)
                if defn and defn.package_dir:
                    return _resolve_under(defn.package_dir / 'assets', parts[2])
        return None

    def do_HEAD(self) -> None:
        path = urlparse(self.path).path
        if path.startswith('/api/admin/'):
            return admin_routes.handle(self)
        if admin_routes.page_path(path) and not admin_routes.protect_page(self):
            return
        if path.startswith(('/rez/', '/html5/assets', '/organized-assets/', '/custom-tanks/')):
            return self._serve_readonly_image(self._resolve_image_route(path), head_only=True)
        super().do_HEAD()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path.startswith('/api/admin/'):
            return admin_routes.handle(self)
        if admin_routes.page_path(path):
            if not admin_routes.protect_page(self):
                return
            if path == '/admin/buff':
                self.send_response(302)
                self.send_header('Location', '/admin/buff/')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            return super().do_GET()
        if path in ('/', '/index.html', '/admin', '/admin/'):
            self.send_response(302)
            self.send_header('Location', '/admin/buff/')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if path == '/health':
            return self._json(200, {
                'ok': True,
                'service': 'bangbang-admin',
                'instance': getattr(self.server, 'admin_instance', ''),
                'managed_game': getattr(self.server, 'admin_backend', None) is not None,
            })
        if path.startswith(('/rez/', '/html5/assets', '/organized-assets/', '/custom-tanks/')):
            return self._serve_readonly_image(self._resolve_image_route(path), head_only=False)
        self.send_error(404)

    def do_POST(self) -> None:
        self._body_drained = False
        try:
            path = urlparse(self.path).path
            if path.startswith('/api/admin/'):
                return admin_routes.handle(self)
            if path == '/__local_stop':
                if self.client_address[0] not in ('127.0.0.1', '::1'):
                    self._drain_body()
                    self.send_error(403)
                    return
                payload = self._read_json()
                instance = getattr(self.server, 'admin_instance', '')
                if not instance or not hmac.compare_digest(str(payload.get('instance') or ''), instance):
                    self.send_error(403)
                    return
                self._json(200, {'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            self._drain_body()
            self.send_error(404)
        finally:
            if not self._body_drained:
                self._drain_body()


class AdminServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address, handler_class, *, instance: str = '', admin_backend=None):
        self.admin_instance = instance
        self.admin_backend = admin_backend
        super().__init__(server_address, handler_class)

    def handle_error(self, request, client_address):
        log.exception('[admin-http] Request failed from %s', client_address)


def create_admin_server(
    *,
    port: int = 0,
    database: Path | None = None,
    admin_key_path: Path | None = None,
    instance: str | None = None,
    admin_backend=None,
    rotate_admin_key: bool = False,
) -> tuple[AdminServer, Path]:
    if database is not None:
        os.environ['BB_DATABASE'] = str(Path(database).resolve())
        storage._resolved_database.cache_clear()
    inst = instance if instance is not None else uuid.uuid4().hex
    httpd = AdminServer(('127.0.0.1', int(port)), AdminHandler, instance=inst, admin_backend=admin_backend)
    try:
        key_path = admin_routes.enable(admin_key_path, initialize_database=admin_backend is None, rotate=rotate_admin_key)
        if admin_backend is None:
            server_telemetry.initialize()
    except BaseException:
        httpd.server_close()
        raise
    return httpd, key_path


def main(argv=None, *, admin_backend=None, rotate_admin_key: bool = False) -> int:
    parser = argparse.ArgumentParser(description='BangBang Web Admin Control')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--stop', action='store_true', help='Dừng Web Admin Control đang chạy')
    parser.add_argument('--database', type=Path, default=ROOT / 'data/bangbang.sqlite3')
    parser.add_argument('--state-dir', type=Path, default=ROOT / 'runtime/state')
    parser.add_argument('--admin-key', type=Path, default=ADMIN_KEY)
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    state_dir = args.state_dir.resolve()
    if args.stop:
        return stop_running_admin(state_dir)

    database = None if admin_backend is not None else args.database.resolve()
    if database is not None and not database.is_file():
        raise RuntimeError('Thiếu database. Kiểm tra lại đường dẫn --database.')
    os.environ['BB_STATE_DIR'] = str(state_dir)
    storage._resolved_database.cache_clear()

    ready_file = state_dir / 'admin_ready.json'
    if rotate_admin_key and ready_file.is_file() and stop_running_admin(state_dir):
        return 1
    with admin_lock(state_dir) as acquired:
        if not acquired:
            if rotate_admin_key:
                raise RuntimeError('Bảng quản trị đang được mở ở cửa sổ khác. Chạy lại run_admin.bat.')
            try:
                existing = json.loads(ready_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise RuntimeError('Web Admin Control đang khởi động. Chờ một lát.')
            if admin_health(existing.get('url', ''), existing.get('instance', '')):
                print('Web Admin Control đã chạy:', existing['url'] + '/admin/buff/')
                if not args.no_browser:
                    webbrowser.open(existing['url'] + '/admin/buff/', new=2)
                return 0
            raise RuntimeError('Web Admin Control đang chạy hoặc đang khởi động.')

        from bangbang.services.game_server_controller import cookie_prefix, load_server_profile
        profile = load_server_profile(ROOT)
        os.environ.setdefault('BB_COOKIE_PREFIX', cookie_prefix(ROOT))
        base_admin_port = int(profile.get('admin_port') or 19100)
        port = int(args.port) if args.port > 0 else available_admin_port(base_admin_port)
        instance = uuid.uuid4().hex
        httpd, key_path = create_admin_server(
            port=port,
            database=database,
            admin_key_path=args.admin_key,
            instance=instance,
            admin_backend=admin_backend,
            rotate_admin_key=rotate_admin_key,
        )
        base = f'http://127.0.0.1:{httpd.server_address[1]}'
        ready_file.write_text(
            json.dumps({'url': base, 'instance': instance, 'pid': os.getpid()}),
            encoding='utf-8',
        )
        print(f"{profile.get('name', 'BANG BANG')} · ADMIN CONTROL SERVER", flush=True)
        print('Web Admin:', base + '/admin/buff/', flush=True)
        print('Khóa mở quản trị:', key_path.resolve(), flush=True)
        print('Quản trị này chạy tách biệt với Game Server (có thể bật/tắt Game Server từ bên trong).', flush=True)
        if not args.no_browser:
            threading.Timer(0.25, lambda: webbrowser.open(base + '/admin/buff/', new=2)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('\nĐã dừng Web Admin Control.')
        finally:
            httpd.server_close()
            ready_file.unlink(missing_ok=True)
            storage.close_cached_connections()
        return 0


def run_cli() -> None:
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('\nĐã dừng Web Admin Control.')
    except Exception as exc:
        print('\nKHÔNG KHỞI ĐỘNG ĐƯỢC WEB ADMIN:', exc, file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    run_cli()
