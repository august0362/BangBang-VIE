"""Gửi/kiểm tra file trên Cloudflare R2 bằng thư viện chuẩn, không cần AWS CLI.

``R2Runner`` nhận đúng hai lệnh mà ``deploy_assets_r2.py`` dùng (``s3 cp`` và
``s3api head-object``) nên truyền thẳng vào tham số ``runner`` của nó. Kết nối được
giữ lại theo từng luồng: kiểm tra ~7.500 file mất cỡ một phút thay vì hàng chục phút.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import http.client
import json
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

EMPTY_SHA = hashlib.sha256(b"").hexdigest()


def sign(method: str, host: str, path: str, headers: dict[str, str], payload_sha: str,
         access: str, secret: str, now: dt.datetime, region: str = "auto") -> dict[str, str]:
    """AWS Signature V4 cho request không có query. ``path`` phải được mã hoá sẵn."""
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    out = {**headers, "host": host, "x-amz-date": stamp, "x-amz-content-sha256": payload_sha}
    canon = {k.lower(): " ".join(str(v).split()) for k, v in out.items()}
    names = ";".join(sorted(canon))
    request = "\n".join([method, path, "", *(f"{k}:{canon[k]}" for k in sorted(canon)),
                         "", names, payload_sha])
    text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope,
                      hashlib.sha256(request.encode()).hexdigest()])
    key = ("AWS4" + secret).encode()
    for part in (stamp[:8], region, "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    mac = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    out["authorization"] = (f"AWS4-HMAC-SHA256 Credential={access}/{scope}, "
                            f"SignedHeaders={names}, Signature={mac}")
    return out


class R2Runner:
    def __init__(self, endpoint: str, access: str, secret: str, *, attempts: int = 4):
        url = urlsplit(endpoint)
        if url.scheme != "https" or not url.netloc:
            raise ValueError("BB_R2_ENDPOINT phải có dạng https://<account>.r2.cloudflarestorage.com")
        self.host, self.attempts = url.netloc, attempts
        self._access, self._secret = access, secret
        self._local = threading.local()

    def request(self, method: str, bucket: str, key: str, body: bytes = b"",
                headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], str]:
        path = "/" + quote(f"{bucket}/{key}", safe="/-_.~")
        sha = hashlib.sha256(body).hexdigest() if body else EMPTY_SHA
        error = ""
        for attempt in range(self.attempts):
            if attempt:
                time.sleep(2 ** (attempt - 1))
            signed = sign(method, self.host, path, headers or {}, sha, self._access,
                          self._secret, dt.datetime.now(dt.timezone.utc))
            conn = getattr(self._local, "conn", None)
            if conn is None:
                conn = self._local.conn = http.client.HTTPSConnection(self.host, timeout=60)
            try:
                conn.request(method, path, body=body if method == "PUT" else None, headers=signed)
                response = conn.getresponse()
                text = response.read().decode("utf-8", "replace")
            except (OSError, http.client.HTTPException) as exc:
                conn.close()
                self._local.conn = None
                error = f"{type(exc).__name__}: {exc}"
                continue
            if response.status in (429, 500, 502, 503, 504):
                error = f"HTTP {response.status}"
                continue
            return response.status, {k.lower(): v for k, v in response.getheaders()}, text
        return 0, {}, error

    def __call__(self, args: list[str]) -> tuple[bool, str, str]:
        def opt(name: str) -> str:
            return args[args.index(name) + 1] if name in args else ""

        if "head-object" in args:
            status, head, text = self.request("HEAD", opt("--bucket"), opt("--key"))
            if status != 200:
                return False, "", f"HTTP {status} {text}".strip()
            found = {"ContentLength": int(head.get("content-length", -1)),
                     "ContentType": head.get("content-type"),
                     "CacheControl": head.get("cache-control"),
                     "Metadata": {k[11:]: v for k, v in head.items() if k.startswith("x-amz-meta-")}}
            if head.get("content-encoding"):
                found["ContentEncoding"] = head["content-encoding"]
            return True, json.dumps(found), ""
        if "cp" in args:
            at = args.index("cp")
            bucket, key = args[at + 2].removeprefix("s3://").split("/", 1)
            headers = {"content-type": opt("--content-type"), "cache-control": opt("--cache-control")}
            if opt("--content-encoding"):
                headers["content-encoding"] = opt("--content-encoding")
            for pair in opt("--metadata").split(","):
                name, _, value = pair.partition("=")
                if name:
                    headers["x-amz-meta-" + name] = value
            status, _head, text = self.request("PUT", bucket, key, Path(args[at + 1]).read_bytes(), headers)
            return status == 200, "", "" if status == 200 else f"HTTP {status} {text[:200]}"
        return False, "", "lệnh không hỗ trợ"
