#!/usr/bin/env python3
"""Đồng bộ thư mục assets/ (không nằm trong git) từ máy này lên container bangbang.

    python tools/sync_assets.py            # xem khác biệt, hỏi trước khi đẩy
    python tools/sync_assets.py --yes      # đẩy luôn không hỏi
    python tools/sync_assets.py --dry-run  # chỉ xem khác biệt

Chỉ đẩy file mới/đã đổi (so SHA-256). Không xoá file nào trên server.
Sidecar nén (.br/.gz) của JSON được tạo lại và đặt mtime = mtime của JSON,
vì server chỉ dùng sidecar khi nó không cũ hơn file gốc.
Trước khi ghi đè, các file cũ bị thay được lưu vào .deploy/backups/assets-before-*.tgz.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import gzip
import io
import os
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hash_cache import HashCache  # noqa: E402

HOST = "ubuntu@100.91.2.29"
CT = "bangbang"
APP = "/opt/bangbang-vie"
ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
SIDECARS = (".br", ".gz")
# Những đường dẫn này nginx/server trả với cache 1 năm (immutable):
# sửa đè cùng tên thì trình duyệt người chơi có thể vẫn giữ bản cũ.
IMMUTABLE_PREFIXES = ("assets/html5/assets/", "assets/rez/")

try:
    import brotli  # type: ignore
except ImportError:
    brotli = None


def ssh(cmd: str, *, input_bytes: bytes | None = None) -> str:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", HOST, cmd], input=input_bytes, capture_output=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr.decode("utf-8", "replace"))
        raise SystemExit(f"Lệnh trên server lỗi (mã {r.returncode})")
    return r.stdout.decode("utf-8", "replace")


def in_ct(script: str) -> str:
    return ssh(f"sudo incus exec {CT} -- bash -c {shlex.quote(script)}")


def local_hashes() -> dict[str, str]:
    cache, out = HashCache(ROOT), {}
    try:
        for p in ASSETS.rglob("*"):
            if p.is_file() and p.suffix not in SIDECARS:
                out[p.relative_to(ROOT).as_posix()] = cache.sha256(p)
    finally:
        cache.save()
    return out


def remote_state() -> tuple[dict[str, str], set[str]]:
    text = in_ct(
        f"cd {APP} && find assets -type f ! -name '*.br' ! -name '*.gz' -print0 | xargs -0 -P 4 -n 200 sha256sum;"
        " echo '#SIDECARS'; find assets -type f \\( -name '*.br' -o -name '*.gz' \\)"
    )
    hashes, sidecars, in_side = {}, set(), False
    for line in text.splitlines():
        if line == "#SIDECARS":
            in_side = True
        elif in_side:
            sidecars.add(line.strip())
        elif line.strip():
            digest, path = line.split(None, 1)
            hashes[path.lstrip("*").strip()] = digest
    return hashes, sidecars


def remote_hashes(paths: list[str]) -> dict[str, str]:
    """Hash của đúng các file này trên server. Gửi tên qua stdin: dòng lệnh dài quá bị cắt cụt."""
    script = f"cd {APP} && xargs -0 -r sha256sum"
    text = ssh(f"sudo incus exec {CT} -- bash -c {shlex.quote(script)}",
               input_bytes="\0".join(paths).encode("utf-8"))
    return {line.split(None, 1)[1].lstrip("*").strip(): line.split()[0] for line in text.splitlines() if line.strip()}


def add_bytes(tar: tarfile.TarFile, name: str, data: bytes, mtime: float) -> None:
    info = tarfile.TarInfo(name)
    # PAX keeps the same fractional timestamp as tar.add() does for the JSON.
    # Rounding down makes the server reject an otherwise valid compressed file.
    info.size, info.mtime, info.mode = len(data), mtime, 0o644
    tar.addfile(info, io.BytesIO(data))


def compare() -> dict:
    """So assets/ với server, in khác biệt. Không ghi gì."""
    if not ASSETS.is_dir():
        raise SystemExit(f"Không thấy {ASSETS}")
    print("Đang so assets/ trên máy này với server…", flush=True)
    with cf.ThreadPoolExecutor(1) as pool:
        remote_job = pool.submit(remote_state)
        local = local_hashes()
        remote, remote_side = remote_job.result()

    new = sorted(p for p in local if p not in remote)
    changed = sorted(p for p in local if p in remote and local[p] != remote[p])
    only_remote = sorted(p for p in remote if p not in local)

    print(f"\nMới: {len(new)}   Đã đổi: {len(changed)}   Chỉ có trên server (giữ nguyên): {len(only_remote)}")
    for tag, items in (("+", new), ("~", changed)):
        for p in items[:200]:
            print(f"  {tag} {p}")
        if len(items) > 200:
            print(f"  … và {len(items) - 200} file nữa")
    risky = [p for p in changed if p.startswith(IMMUTABLE_PREFIXES)]
    if risky:
        print("\nCẢNH BÁO: các file sau bị sửa đè cùng tên ở đường dẫn cache 1 năm;"
              " người chơi cũ có thể vẫn thấy bản cũ (nên đổi tên file + sửa catalog):")
        for p in risky:
            print(f"  ! {p}")
    if not new and not changed:
        print("\nServer đã khớp với local. Không có gì để đẩy.")
    return {"local": local, "remote_side": remote_side, "new": new, "changed": changed}


def push(diff: dict) -> None:
    """Đẩy phần khác biệt do compare() tìm ra và kiểm lại hash."""
    local, remote_side = diff["local"], diff["remote_side"]
    new, changed = diff["new"], diff["changed"]
    upload = new + changed
    side_targets = [p for p in upload if p.endswith(".json") and
                    (f"{p}.br" in remote_side or f"{p}.gz" in remote_side or p.count("/") == 2)]
    stale_br: list[str] = []
    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = Path(tmp) / "assets.tar"
        with tarfile.open(tar_path, "w") as tar:
            for rel in upload:
                src = ROOT / rel
                tar.add(src, arcname=rel, recursive=False)
                total += src.stat().st_size
            for rel in side_targets:
                src = ROOT / rel
                raw, mtime = src.read_bytes(), src.stat().st_mtime
                add_bytes(tar, rel + ".gz", gzip.compress(raw, compresslevel=9, mtime=0), mtime)
                if brotli is not None:
                    add_bytes(tar, rel + ".br", brotli.compress(raw, quality=11), mtime)
                elif f"{rel}.br" in remote_side:
                    stale_br.append(rel + ".br")
        print(f"\nĐang tải {len(upload)} file ({total / 1e6:.1f} MB) + {len(side_targets)} sidecar…", flush=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        remote_tmp = f"/tmp/bb-assets-{stamp}.tar"
        subprocess.run(["scp", "-q", str(tar_path), f"{HOST}:{remote_tmp}"], check=True)

    replace = changed + [p + s for p in side_targets for s in SIDECARS if p + s in remote_side]
    list_txt = "\n".join(replace) + "\n"
    ssh(f"sudo incus file push {remote_tmp} {CT}{APP}/.deploy/assets-incoming.tar && rm -f {remote_tmp}")
    ssh(f"sudo incus exec {CT} -- tee {APP}/.deploy/assets-replace.txt >/dev/null", input_bytes=list_txt.encode())
    in_ct(f"""set -euo pipefail
cd {APP}
if [ -s .deploy/assets-replace.txt ]; then
  tar -czf .deploy/backups/assets-before-{stamp}.tgz -T .deploy/assets-replace.txt
fi
tar -xf .deploy/assets-incoming.tar --no-same-owner
{"rm -f " + " ".join(shlex.quote(p) for p in stale_br) if stale_br else ":"}
rm -f .deploy/assets-incoming.tar .deploy/assets-replace.txt
chmod 0700 .deploy/backups
""")

    print("Đang kiểm tra lại hash…", flush=True)
    got = remote_hashes(upload)
    bad = [p for p in upload if got.get(p) != local[p]]
    if bad:
        raise SystemExit(f"LỖI: {len(bad)} file không khớp hash: {bad[:10]}")
    print(f"Xong: {len(upload)} file khớp hash."
          + (f" Backup bản cũ: {APP}/.deploy/backups/assets-before-{stamp}.tgz" if replace else ""))
    if brotli is None:
        print("(Chưa có module brotli nên không tạo .br; chạy 'pip install brotli' để nén tốt hơn.)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
    ap.add_argument("--dry-run", action="store_true", help="chỉ liệt kê khác biệt")
    args = ap.parse_args()

    diff = compare()
    if args.dry_run or not (diff["new"] or diff["changed"]):
        return
    if not args.yes and input("\nĐẩy lên server? [y/N] ").strip().lower() != "y":
        print("Huỷ.")
        return
    push(diff)


if __name__ == "__main__":
    main()
