"""HTTP routing and security enforcement for the developer-only Tank Studio (M11.5 Phase 3).

Disabled by default; returns 404 unless explicitly enabled via
``BB_ENABLE_TANK_STUDIO=1`` or ``--enable-tank-studio``. Enforces loopback-only
access, same-origin POST validation, CSP headers, and strict path-traversal
checks without exposing arbitrary filesystem paths or touching ``data/bangbang.sqlite3``.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from bangbang.application.paths import CLIENT_DIST_DIR, HTML5_ASSETS_DIR
from bangbang.services import tank_studio

_SAFE_JSON = re.compile(r"^[A-Za-z0-9_.-]+\.json$")
_SAFE_BUNDLE = re.compile(r"^[A-Za-z0-9_.-]+\.(?:js|css)$")
_MAX_POST_BYTES = 65_536


def is_studio_path(path: str) -> bool:
    """Return True if *path* belongs to Tank Studio or its bundle mount when enabled."""
    if path == "/dev/tank-studio" or path.startswith("/dev/tank-studio/"):
        return True
    if path == "/api/dev/tank-studio" or path.startswith("/api/dev/tank-studio/"):
        return True
    if path.startswith("/bundles/") and tank_studio.is_enabled():
        return True
    return False


def _send_studio_headers(handler, *, content_type: str, cache_control: str = "no-store") -> None:
    handler.send_header("Content-Type", content_type)
    handler.send_header("Cache-Control", cache_control)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "DENY")
    handler.send_header("Referrer-Policy", "no-referrer")


def _send_json(handler, code: int, payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    _send_studio_headers(handler, content_type="application/json; charset=UTF-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def _send_file(handler, target: Path, *, head_only: bool = False, is_html: bool = False) -> None:
    try:
        st = target.stat()
    except OSError:
        handler.send_error(404)
        return
    etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
    inm = handler.headers.get("If-None-Match")
    if inm and (inm.strip() == etag or etag in {t.strip() for t in inm.split(",")}):
        handler.send_response(304)
        handler.send_header("ETag", etag)
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return

    accept_enc = (handler.headers.get("Accept-Encoding") or "").lower()
    use_gzip = False
    data = b""
    if not head_only:
        if target.suffix.lower() in (".json", ".js", ".css", ".html") and st.st_size >= 1024 and "gzip" in accept_enc:
            gz_cand = target.with_name(target.name + ".gz")
            try:
                if gz_cand.is_file() and gz_cand.stat().st_mtime_ns >= st.st_mtime_ns:
                    data = gz_cand.read_bytes()
                    use_gzip = True
            except OSError:
                use_gzip = False
            if not use_gzip:
                data = gzip.compress(target.read_bytes(), compresslevel=3)
                use_gzip = True
        else:
            data = target.read_bytes()

    ctype = handler.guess_type(str(target))
    if target.suffix.lower() == ".js":
        ctype = "application/javascript; charset=UTF-8"
    elif target.suffix.lower() == ".css":
        ctype = "text/css; charset=UTF-8"
    elif target.suffix.lower() == ".json":
        ctype = "application/json; charset=UTF-8"
    elif target.suffix.lower() == ".html":
        ctype = "text/html; charset=UTF-8"

    cache_ctrl = "no-cache" if "/bundles/" in handler.path else "no-store"
    handler.send_response(200)
    _send_studio_headers(handler, content_type=ctype, cache_control=cache_ctrl)
    if is_html:
        handler.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data: blob:; media-src 'self' data: blob:; "
            "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'",
        )
    handler.send_header("ETag", etag)
    handler.send_header("Last-Modified", handler.date_time_string(st.st_mtime))
    if use_gzip:
        handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Vary", "Accept-Encoding")
        handler.send_header("Content-Length", str(len(data)))
    else:
        handler.send_header("Content-Length", str(st.st_size if head_only else len(data)))
    handler.end_headers()
    if not head_only:
        handler.wfile.write(data)


def _same_loopback_origin(handler) -> bool:
    origin = handler.headers.get("Origin")
    if origin is None:
        return True
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _read_json_body(handler) -> dict:
    try:
        length = int(handler.headers.get("Content-Length") or "0")
    except ValueError:
        raise ValueError("Invalid Content-Length")
    if length < 0 or length > _MAX_POST_BYTES:
        raise ValueError("Request body too large")
    raw = handler.rfile.read(length) if length > 0 else b"{}"
    handler._body_drained = True
    data = json.loads(raw.decode("utf-8") or "{}")
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object")
    return data


def handle(handler, *, head_only: bool = False) -> bool:
    """Handle Tank Studio routes. Returns True if response was sent."""
    path = urlsplit(handler.path).path

    if not tank_studio.is_enabled():
        if path.startswith("/bundles/"):
            return False
        handler.send_error(404)
        return True

    client_ip = handler.client_address[0] if getattr(handler, "client_address", None) else ""
    if not tank_studio.is_loopback(client_ip):
        _send_json(handler, 403, {"error": "forbidden", "message": "Tank Studio is loopback-only."})
        return True

    cmd = getattr(handler, "command", "GET").upper()
    if cmd == "POST":
        if not _same_loopback_origin(handler):
            _send_json(handler, 403, {"error": "forbidden_origin", "message": "Invalid request origin."})
            return True
        if not path.startswith("/api/dev/tank-studio/practice/"):
            _send_json(handler, 404, {"error": "not_found"})
            return True
        try:
            body = _read_json_body(handler)
            if path == "/api/dev/tank-studio/practice/create":
                tank_id = int(body.get("tankId") or 0)
                ext_id = int(body["externalId"]) if body.get("externalId") else None
                snap = tank_studio.PRACTICE_MANAGER.create_session(
                    tank_id,
                    external_id=ext_id,
                    spawn_enemy=bool(body.get("spawnEnemy", True)),
                    spawn_ally=bool(body.get("spawnAlly", False)),
                )
                _send_json(handler, 200, snap)
            elif path == "/api/dev/tank-studio/practice/action":
                snap = tank_studio.PRACTICE_MANAGER.step_or_action(body)
                _send_json(handler, 200, snap)
            elif path == "/api/dev/tank-studio/practice/close":
                res = tank_studio.PRACTICE_MANAGER.close_session(str(body.get("sessionId") or ""))
                _send_json(handler, 200, res)
            else:
                _send_json(handler, 404, {"error": "not_found"})
        except KeyError as exc:
            _send_json(handler, 404, {"error": "session_not_found", "message": str(exc)})
        except ValueError as exc:
            _send_json(handler, 400, {"error": "bad_request", "message": str(exc)})
        except Exception as exc:
            _send_json(handler, 500, {"error": "practice_error", "message": str(exc)})
        return True

    if cmd not in ("GET", "HEAD"):
        _send_json(handler, 405, {"error": "method_not_allowed"})
        return True

    if path == "/dev/tank-studio":
        handler.send_response(302)
        handler.send_header("Location", "/dev/tank-studio/")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return True

    if path in ("/dev/tank-studio/", "/dev/tank-studio/index.html"):
        studio_html = (CLIENT_DIST_DIR / "dev" / "tank-studio" / "index.html").resolve()
        if not studio_html.is_file():
            _send_json(
                handler,
                503,
                {
                    "error": "studio_not_built",
                    "message": "Run `npm --prefix client run build` to build /dev/tank-studio/.",
                },
            )
            return True
        _send_file(handler, studio_html, head_only=head_only, is_html=True)
        return True

    if path.startswith("/bundles/"):
        fname = unquote(path[len("/bundles/"):])
        if not _SAFE_BUNDLE.fullmatch(fname) or "\\" in fname:
            handler.send_error(404)
            return True
        bundles_dir = (CLIENT_DIST_DIR / "bundles").resolve()
        target = (bundles_dir / fname).resolve()
        if not target.is_relative_to(bundles_dir) or not target.is_file():
            handler.send_error(404)
            return True
        _send_file(handler, target, head_only=head_only)
        return True

    if path.startswith("/dev/tank-studio/"):
        rel = unquote(path[len("/dev/tank-studio/"):])
        if _SAFE_JSON.fullmatch(rel) and "\\" not in rel:
            base = HTML5_ASSETS_DIR.resolve()
            target = (base / rel).resolve()
            if target.is_relative_to(base) and target.is_file():
                _send_file(handler, target, head_only=head_only)
                return True
        handler.send_error(404)
        return True

    if path == "/api/dev/tank-studio/tanks":
        _send_json(handler, 200, tank_studio.list_tanks())
        return True

    if path.startswith("/api/dev/tank-studio/tanks/"):
        ident = unquote(path[len("/api/dev/tank-studio/tanks/"):]).strip("/")
        if not ident or "/" in ident or "\\" in ident or ".." in ident:
            _send_json(handler, 404, {"error": "not_found"})
            return True
        detail = tank_studio.get_tank_detail(ident)
        if detail is None:
            _send_json(handler, 404, {"error": "tank_not_found"})
            return True
        _send_json(handler, 200, detail)
        return True

    if path.startswith("/api/dev/tank-studio/custom-asset/"):
        rel = unquote(path[len("/api/dev/tank-studio/custom-asset/"):])
        parts = [p for p in rel.split("/") if p]
        if len(parts) != 2 or any(p in (".", "..") or "\\" in p for p in parts):
            handler.send_error(404)
            return True
        target = tank_studio.resolve_custom_preview_asset(parts[0], parts[1])
        if target is None:
            handler.send_error(404)
            return True
        _send_file(handler, target, head_only=head_only)
        return True

    handler.send_error(404)
    return True
