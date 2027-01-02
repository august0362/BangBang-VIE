#!/usr/bin/env python3
"""Ảnh và âm thanh tự làm cho tank: từ ảnh gốc PNG tới file nhẹ trên CDN, một lệnh.

    python tools/art.py                       # nén ảnh mới/đã sửa, cập nhật danh mục
    python tools/art.py --check               # chỉ xem đã đủ chưa, không ghi gì (deploy tự gọi)
    python tools/art.py --new ten --tank 10000077   # tạo bộ ảnh mới

Ảnh gốc:   art_src/<bộ>/*.png|mp3|wav|ogg và art_src/<bộ>/pack.json   (trong git, không gửi cho người chơi)
Sinh ra:   assets/html5/assets/custom/<bộ>/<tên>.<mã băm>.webp        (CDN và server, tên đổi khi ảnh đổi)
           assets/html5/custom_art_catalog.json                       (skin nào cần ảnh nào, để tải trước)
           client/dist/bundles/art_data.js                            (kích thước, mã băm cho game)
Không sửa tay ba thứ sinh ra. Cách dùng: AGENTS.md, mục "Khi thêm hoặc sửa ảnh, hiệu ứng, icon, âm thanh cho tank".
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import io
import json
import re
import sys
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "art_src"
OUT = ROOT / "assets/html5/assets/custom"
CATALOG = ROOT / "assets/html5/custom_art_catalog.json"
DATA = ROOT / "client/dist/bundles/art_data.js"
CLIENT = ROOT / "client/dist"
URL = "/html5/assets/custom/"
AUDIO = {".mp3", ".wav", ".ogg"}
MEDIA = AUDIO | {".png", ".webp", ".jpg", ".jpeg", ".gif", ".mp4"}
QUALITY = 90          # ảnh hiệu ứng; đổi riêng từng bộ bằng "quality" trong pack.json
SMALL = 200_000       # dưới ngần này điểm ảnh (icon, thân xe) thì nén không mất chi tiết
MAX_SIDE = 4096       # cạnh dài nhất mà mọi card đồ họa đều nhận
SKIN_BUDGET = 6.0     # MB mỗi skin; quá mức này vào trận sẽ chậm
NAME = re.compile(r"[a-z0-9][a-z0-9_]*")


class ArtError(Exception):
    pass


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def packs() -> dict[str, dict]:
    found = {}
    for path in sorted(SRC.glob("*/pack.json")):
        try:
            found[path.parent.name] = json.loads(path.read_text("utf-8"))
        except ValueError as exc:
            raise ArtError(f"{path.relative_to(ROOT)} sai cú pháp JSON: {exc}") from exc
    for folder in sorted(p for p in SRC.iterdir() if p.is_dir()) if SRC.is_dir() else ():
        if folder.name not in found:
            raise ArtError(f"art_src/{folder.name} thiếu pack.json. Tạo bằng: python tools/art.py --new {folder.name} --tank <mã tank>")
    return found


def sources(all_packs: dict[str, dict]) -> dict[str, Path]:
    """logical ("zoro/wave_base.png") -> file gốc."""
    out = {}
    for pack in all_packs:
        for path in sorted((SRC / pack).iterdir()):
            if path.name == "pack.json":
                continue
            if path.suffix.lower() not in AUDIO | {".png", ".jpg"}:
                raise ArtError(f"art_src/{pack}/{path.name}: chỉ nhận PNG, MP3, WAV, OGG, và JPG cho nền bản đồ.")
            if not NAME.fullmatch(path.stem) or path.suffix != path.suffix.lower():
                raise ArtError(f"art_src/{pack}/{path.name}: tên file chỉ dùng chữ thường không dấu, số và gạch dưới.")
            out[f"{pack}/{path.name}"] = path
    return out


def encode(raw: bytes, suffix: str, quality: int) -> tuple[bytes, str, dict]:
    if suffix in AUDIO:
        return raw, suffix, {}
    from PIL import Image
    image = Image.open(io.BytesIO(raw))
    width, height = image.size
    if max(width, height) > MAX_SIDE:
        raise ArtError(f"ảnh {width}x{height} quá lớn, mỗi cạnh tối đa {MAX_SIDE}.")
    image = image.convert("RGBA")
    buffer = io.BytesIO()
    if width * height <= SMALL:
        image.save(buffer, "WEBP", lossless=True, method=6)
    else:
        image.save(buffer, "WEBP", quality=quality, alpha_quality=100, method=4)
    best, kind = buffer.getvalue(), ".webp"
    if len(best) >= len(raw):
        best, kind = raw, suffix
    return best, kind, {"width": width, "height": height}


def read_catalog() -> dict:
    try:
        return json.loads(CATALOG.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def disk(record: dict) -> Path:
    return OUT / record["url"][len(URL):]


def build(*, write: bool) -> tuple[dict, list[str]]:
    """Trả danh mục mới và danh sách việc còn thiếu (rỗng = đã khớp)."""
    all_packs = packs()
    files = sources(all_packs)
    known = read_catalog().get("assets") or {}
    todo, assets, problems = [], {}, []
    for logical, path in files.items():
        raw = path.read_bytes()
        quality = int(all_packs[path.parent.name].get("quality", QUALITY))
        source = sha256(raw + (f"|q{quality}".encode() if path.suffix in (".png", ".jpg") else b""))
        record = known.get(logical)
        # Giữ file đã nén khi ảnh gốc không đổi: bản Pillow khác sẽ cho mã băm khác.
        if record and record.get("source") == source and disk(record).is_file() and disk(record).stat().st_size == record["bytes"]:
            assets[logical] = record
        else:
            todo.append((logical, path, raw, quality, source))
            problems.append(f"{logical}: " + ("ảnh gốc đã đổi hoặc thiếu file nén" if record else "chưa nén"))

    def work(item):
        logical, path, raw, quality, source = item
        try:
            data, suffix, size = encode(raw, path.suffix, quality)
        except ArtError as exc:
            raise ArtError(f"art_src/{logical}: {exc}") from exc
        digest = sha256(data)
        url = f"{URL}{path.parent.name}/{path.stem}.{digest[:12]}{suffix}"
        record = {"logical": logical, "url": url, **size, "bytes": len(data), "sha256": digest, "source": source}
        target = disk(record)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"  {logical}: {len(raw) / 1000:.0f} KB -> {len(data) / 1000:.0f} KB", flush=True)
        return logical, record

    if write and todo:
        with cf.ThreadPoolExecutor(4) as pool:
            assets.update(pool.map(work, todo))

    tanks: dict[str, dict[str, list[str]]] = {}
    used = set()
    for pack, spec in all_packs.items():
        for tank, skins in (spec.get("tanks") or {}).items():
            for skin, patterns in skins.items():
                rows = tanks.setdefault(str(tank), {}).setdefault(str(skin), [])
                for pattern in patterns:
                    hits = [n for n in files if n.startswith(pack + "/") and fnmatch(n.split("/", 1)[1], pattern)]
                    if not hits:
                        raise ArtError(f'art_src/{pack}/pack.json: "{pattern}" (skin {skin}) không khớp file nào.')
                    rows.extend(n for n in hits if n not in rows)
                    used.update(hits)
        spec_unused = [n for n in files if n.startswith(pack + "/") and n not in used and not any(
            fnmatch(n.split("/", 1)[1], p) for p in spec.get("later", ()))]
        if spec_unused:
            raise ArtError(f'art_src/{pack}/pack.json: chưa ghi skin nào dùng {", ".join(spec_unused[:5])}'
                           ' (hoặc đưa vào "later" nếu chỉ tải khi cần).')
    catalog = {"schemaVersion": 1, "assets": dict(sorted(assets.items())),
               "tanks": {t: {s: sorted(v) for s, v in sorted(rows.items())} for t, rows in sorted(tanks.items())}}
    return catalog, problems


def client_data(catalog: dict) -> str:
    rows = [f'  "{logical}": ["{r["url"][len(URL):]}", {r["bytes"]}, "{r["sha256"]}"'
            + (f', {r["width"]}, {r["height"]}' if "width" in r else "") + "],"
            for logical, r in catalog["assets"].items()]
    tanks = [f"  {t}: {json.dumps(v, separators=(',', ':'))}," for t, v in catalog["tanks"].items()]
    return "\n".join(["// Sinh tự động bởi tools/art.py, đừng sửa tay.",
                      "// logical: [file, bytes, sha256, width, height]", "export const files = {", *rows, "};",
                      "// tank: {skin: [ảnh tải trước khi vào trận]}", "export const tanks = {", *tanks, "};", ""])


def same(path: Path, text: str) -> bool:
    return path.is_file() and path.read_bytes().replace(b"\r\n", b"\n") == text.encode()


def dumps(catalog: dict) -> str:
    return json.dumps(catalog, ensure_ascii=False, indent=1) + "\n"


def stray() -> list[str]:
    """Ảnh, âm thanh để lẫn trong code: CDN không thấy và không được tải trước."""
    return [p.relative_to(ROOT).as_posix() for p in sorted(CLIENT.rglob("*"))
            if p.suffix.lower() in MEDIA and p.is_file() and p.relative_to(CLIENT).parts[0] != "entry"]


def leftovers(catalog: dict) -> list[Path]:
    """File trong thư mục sinh ra mà danh mục không dùng."""
    live = {disk(r) for r in catalog["assets"].values()}
    return [p for p in sorted(OUT.rglob("*")) if p.is_file() and p not in live]


def clean(catalog: dict) -> None:
    """Xoá bản nén cũ do chính công cụ này sinh ra (tên khớp mã băm nội dung). File khác để nguyên cho check() báo."""
    for path in leftovers(catalog):
        if path.name.split(".")[-2:-1] == [sha256(path.read_bytes())[:12]]:
            path.unlink()
            print(f"  bỏ bản cũ {path.relative_to(OUT).as_posix()}")


def weights(catalog: dict) -> list[tuple[float, str, str]]:
    return sorted(((sum(catalog["assets"][n]["bytes"] for n in names if n in catalog["assets"]) / 1e6, tank, skin)
                   for tank, skins in catalog["tanks"].items() for skin, names in skins.items()), reverse=True)


def check() -> list[str]:
    """Danh sách lỗi; rỗng nghĩa là deploy được."""
    try:
        catalog, problems = build(write=False)
    except ArtError as exc:
        return [str(exc)]
    if not problems and not (same(CATALOG, dumps(catalog)) and same(DATA, client_data(catalog))):
        problems.append("danh mục ảnh chưa cập nhật")
    if not problems:
        problems += [f"{p.relative_to(ROOT).as_posix()}: file thừa. Bản nén cũ thì chạy lại tools/art.py; ảnh tự bỏ vào thì chuyển sang art_src/<bộ>/"
                     for p in leftovers(catalog)]
    problems += [f"{path}: ảnh nằm trong code, chuyển vào art_src/<bộ>/" for path in stray()]
    problems += [f"tank {t} skin {s} nặng {mb:.1f} MB, tối đa {SKIN_BUDGET:.0f} MB: giảm khung hình, kích thước hoặc quality"
                 for mb, t, s in weights(catalog) if mb > SKIN_BUDGET]
    return problems


def new_pack(name: str, tank: int) -> None:
    if not NAME.fullmatch(name):
        raise ArtError("Tên bộ ảnh chỉ dùng chữ thường không dấu, số và gạch dưới.")
    folder = SRC / name
    if folder.exists():
        raise ArtError(f"art_src/{name} đã có.")
    base = json.loads((ROOT / "assets/html5/m6_asset_catalog.json").read_text("utf-8"))["dependencyManifests"]["tanks"].get(str(tank))
    looks = [*(base.get("baseByExternal") or {}), *(base.get("skins") or {})] if base else []
    for path in (ROOT / "assets/tanks").glob("*/manifest.json"):
        doc = json.loads(path.read_text("utf-8"))
        if doc.get("tankId") == tank:
            looks += [str(s) for s in (doc.get("appearances") or {}).get("skins") or ()]
    looks = sorted(set(looks), key=int) or ["<mã skin>"]
    folder.mkdir(parents=True)
    (folder / "pack.json").write_text(json.dumps({"tanks": {str(tank): {look: ["*"] for look in looks}}}, indent=1) + "\n", "utf-8")
    print(f"Đã tạo art_src/{name}/pack.json cho tank {tank}, skin: {', '.join(looks)}.\n"
          "Bỏ PNG vào đó, sửa pack.json để mỗi skin chỉ lấy ảnh của nó, rồi chạy: python tools/art.py")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="chỉ kiểm tra, không ghi gì")
    ap.add_argument("--new", metavar="TÊN", help="tạo bộ ảnh mới")
    ap.add_argument("--tank", type=int, help="mã tank cho --new")
    args = ap.parse_args()
    try:
        if args.new:
            if not args.tank:
                raise ArtError("--new cần thêm --tank <mã tank>.")
            new_pack(args.new, args.tank)
            return 0
        if not args.check:
            catalog, _ = build(write=True)
            for path, text in ((CATALOG, dumps(catalog)), (DATA, client_data(catalog))):
                if not same(path, text):
                    path.write_bytes(text.encode())
                    print(f"Đã ghi {path.relative_to(ROOT).as_posix()}")
            clean(catalog)
            for mb, tank, skin in weights(catalog):
                print(f"  tank {tank} skin {skin}: {mb:.1f} MB")
        problems = check()
    except ArtError as exc:
        problems = [str(exc)]
    if problems:
        print("\nDỪNG: ảnh tự làm chưa sẵn sàng:\n" + "\n".join("  - " + p for p in problems[:30]))
        return 1
    print("ẢNH XONG. Danh mục, file nén và game đã khớp nhau.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
