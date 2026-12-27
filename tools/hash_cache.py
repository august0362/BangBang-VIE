"""SHA-256 của file trong assets/, nhớ lại giữa các lần chạy để không đọc lại hơn 2 GB.

Chỉ dùng lại kết quả cũ khi cỡ và giờ sửa của file còn y nguyên. Nghi ngờ thì xoá
runtime/asset-hash-cache.json, lần chạy sau sẽ đọc lại toàn bộ.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRESH_NS = 2_000_000_000  # file vừa sửa trong 2 giây: có thể sửa tiếp mà giờ không đổi, chưa nhớ


def read_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class HashCache:
    def __init__(self, root: Path = ROOT) -> None:
        self.assets = root / "assets"
        self.file = root / "runtime" / "asset-hash-cache.json"
        self.changed = False
        try:
            self.known = json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            self.known = {}
        if not isinstance(self.known, dict):
            self.known = {}

    def sha256(self, path: Path) -> str:
        try:
            key = path.relative_to(self.assets).as_posix()
        except ValueError:
            return read_sha256(path)
        before = path.stat()
        entry = self.known.get(key)
        if isinstance(entry, list) and entry[:2] == [before.st_size, before.st_mtime_ns]:
            return entry[2]
        digest = read_sha256(path)
        after = path.stat()
        if ((after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
                and time.time_ns() - after.st_mtime_ns > FRESH_NS):
            self.known[key] = [after.st_size, after.st_mtime_ns, digest]
            self.changed = True
        return digest

    def save(self) -> None:
        if not self.changed:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(f"{self.file.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.known, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.file)
        self.changed = False
