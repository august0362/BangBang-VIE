"""Private game status and moderation over a permission-gated Unix socket."""
import http.client
import json
import os
import socket
import socketserver
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path


class _Connection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost', timeout=2)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def request_control(socket_path, route, payload=None):
    conn = _Connection(socket_path)
    try:
        method = 'GET' if payload is None else 'POST'
        conn.request(method, route, None if payload is None else json.dumps(payload))
        response = conn.getresponse()
        return json.loads(response.read(1024 * 1024)) if response.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()


class _Handler(BaseHTTPRequestHandler):
    timeout = 2

    def log_message(self, format, *args):
        pass

    def _reply(self, payload):
        data = json.dumps(payload).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != '/status':
            return self.send_error(404)
        self._reply(self.server.snapshot())

    def do_POST(self):
        if self.path not in ('/kick', '/mail'):
            return self.send_error(404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4096:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, TimeoutError):
            return self.send_error(400)
        if self.path == '/mail':
            ident = payload.get('profile_id')
            if type(ident) is not int or not 0 < ident <= 0xffffffff:
                return self.send_error(400)
            from bangbang.services import mail_service
            mail_service.notify(ident)
            return self._reply({'ok': True})
        from bangbang.network import ws_bridge
        if payload.get('all_non_admin') is True:
            allowed = {'admin'} if payload.get('allow_admin', True) else set()
            kicked = ws_bridge.kick_all(except_usernames=allowed)
        elif isinstance(payload.get('username'), str) and payload['username']:
            kicked = ws_bridge.kick_username(payload['username'])
        else:
            return self.send_error(400)
        self._reply({'ok': True, 'kicked': kicked})


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def server_close(self):
        super().server_close()
        Path(self.server_address).unlink(missing_ok=True)


def serve_control(path, snapshot):
    target = Path(path)
    if target.is_socket():
        target.unlink()
    server = _Server(path, _Handler)
    server.snapshot = snapshot
    os.chmod(path, 0o660)
    threading.Thread(target=server.serve_forever, name='bb-private-control', daemon=True).start()
    return server
