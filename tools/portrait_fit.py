"""Đo thân tank trong từng ảnh chân dung, để mọi tank hiện cùng một cỡ ở sảnh, kho, phòng và lúc chọn tank.

    python -B -X utf8 tools/portrait_fit.py            đo lại, ghi client/dist/bundles/portrait_bodies.js
    python -B -X utf8 tools/portrait_fit.py --check    chỉ xem file đó còn đúng với ảnh không

Chạy lại khi thêm tank, thêm skin hoặc đổi ảnh chân dung. Mất khoảng một phút, cần node và Pillow.
Ảnh chưa đo vẫn hiện được: trình duyệt tự đo lúc mở, chỉ kém chính xác hơn.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import deque
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "client/dist/bundles/portrait_bodies.js"
PAD = 250          # tranh có phần nằm ngoài khung 200x200
SOLID = 144        # từ độ đục này là thân tank, dưới nữa là hào quang
VISIBLE = 40       # từ độ đục này mắt còn thấy rõ, không được để bị cắt
TRIM = 0.01        # bỏ 1% ở mỗi mép: đầu nòng, râu, tia lửa
CELL = 4


def file_of(url: str) -> Path:
    path = unquote(urlsplit(url).path).lstrip("/")
    if "/client/dist/assets/" in path:  # ảnh tự làm, node đọc thẳng trong client/dist
        path = "html5/assets/" + path.split("/client/dist/assets/", 1)[1]
    return ROOT / "assets" / path


@lru_cache(3)
def picture(url: str) -> Image.Image:
    with Image.open(file_of(url)) as image:
        return image.convert("RGBA").getchannel("A")


def draw(pose: list[dict]) -> np.ndarray:
    """Độ đục của một tư thế, mỗi điểm là một đơn vị của khung 200x200."""
    alpha = np.zeros((200 + 2 * PAD, 200 + 2 * PAD), np.float32)
    for piece in pose:
        image = picture(piece["url"])
        if "cropX" in piece:
            zoom = image.width / piece["sheetWidth"] if piece["sheetWidth"] else 1
            left, top = -piece["cropX"] * zoom, -piece["cropY"] * zoom
            image = image.crop((round(left), round(top), round(left + piece["w"] * zoom), round(top + piece["h"] * zoom)))
        image = image.resize((max(1, round(piece["w"])), max(1, round(piece["h"]))), Image.Resampling.BOX)
        x, y = round(piece["x"]) + PAD, round(piece["y"]) + PAD
        part = np.asarray(image, np.float32)[max(0, -y):, max(0, -x):]
        x, y = max(0, x), max(0, y)
        part = part[:alpha.shape[0] - y, :alpha.shape[1] - x]
        under = alpha[y:y + part.shape[0], x:x + part.shape[1]]
        under += part * (1 - under / 255)
    return alpha


def without_badges(alpha: np.ndarray) -> np.ndarray:
    """Bỏ mảnh nhỏ nằm tách hẳn khỏi tank, như nhãn "bản giới hạn" ở góc ảnh."""
    size = alpha.shape[0] // CELL
    blocks = (alpha >= SOLID).reshape(size, CELL, size, CELL).sum((1, 3))
    seen, lumps = blocks == 0, []
    for start in zip(*np.nonzero(blocks)):
        if seen[start]:
            continue
        seen[start] = True
        queue, cells = deque([start]), []
        while queue:
            row, col = queue.popleft()
            cells.append((row, col))
            for r in range(max(0, row - 1), min(size, row + 2)):
                for c in range(max(0, col - 1), min(size, col + 2)):
                    if not seen[r, c]:
                        seen[r, c] = True
                        queue.append((r, c))
        cells = np.array(cells)
        lumps.append((int(blocks[cells[:, 0], cells[:, 1]].sum()), cells.min(0), cells.max(0)))
    if len(lumps) < 2:
        return alpha
    main, low, high = max(lumps, key=lambda lump: lump[0])
    for count, top_left, bottom_right in lumps:
        gap = max(*(low - bottom_right), *(top_left - high)) * CELL
        if count < 0.15 * main and gap > 12:
            alpha = alpha.copy()
            (top, left), (bottom, right) = (top_left - 1) * CELL, (bottom_right + 2) * CELL
            alpha[max(0, top):bottom, max(0, left):right] = 0
    return alpha


def span(weights: np.ndarray) -> tuple[int, int]:
    total = np.cumsum(weights)
    return int(np.searchsorted(total, total[-1] * TRIM, "right")), int(np.searchsorted(total, total[-1] * (1 - TRIM))) + 1


def measure(poses: list[list[dict]]) -> list[int] | None:
    """[trái, trên, rộng, cao, số điểm đục, phần nhô thêm trái/trên/phải/dưới], chung cho cả hoạt ảnh."""
    bodies, edges = [], []
    for pose in poses:
        alpha = without_badges(draw(pose))
        solid = np.where(alpha >= SOLID, alpha, 0)
        if not solid.any():
            continue
        (left, right), (top, bottom) = span(solid.sum(0)), span(solid.sum(1))
        rows, cols = np.nonzero(alpha >= VISIBLE)
        bodies.append((left, top, right, bottom, np.count_nonzero(solid)))
        edges.append((cols.min(), rows.min(), cols.max() + 1, rows.max() + 1))
    if not bodies:
        return None
    left, top, right, bottom, area = (round(float(value)) for value in np.median(np.array(bodies), axis=0))
    low, high = np.array(edges).min(0), np.array(edges).max(0)
    over = [left - low[0], top - low[1], high[2] - right, high[3] - bottom]
    return [left - PAD, top - PAD, right - left, bottom - top, area, *(max(0, int(value)) for value in over)]


def build() -> str:
    with tempfile.TemporaryDirectory() as folder:
        listing = Path(folder) / "pictures.json"
        subprocess.run(["node", str(ROOT / "tools/portrait_page.mjs"), str(listing)], check=True)
        pictures = json.loads(listing.read_text(encoding="utf-8"))
    # Ảnh dùng chung một tấm lớn thì đo liền nhau, đỡ mở lại.
    pictures.sort(key=lambda item: item[1][0][0]["url"] if item[1][0] else "")
    bodies = {}
    for name, poses in pictures:
        if body := measure(poses):
            bodies[name] = body
        else:
            print(f"Bỏ qua {name}: ảnh không có phần nào đủ đục để đo.")
    rows = ",\n".join(f'  "{name}": [{", ".join(map(str, bodies[name]))}]'
                      for name in sorted(bodies, key=lambda name: (int(name.rstrip("h")), name)))
    return ("// Generated by tools/portrait_fit.py. Run it again after adding a tank, a skin or a new portrait.\n"
            "// Portrait id (h = its selection head picture): body left, top, width, height, solid pixels,\n"
            "// then how far glow and antennas stick out to the left, top, right and bottom.\n"
            f"export const PORTRAIT_BODIES = {{\n{rows},\n}};\n")


def main() -> int:
    text = build()
    count = text.count("\n  \"")
    if "--check" in sys.argv[1:]:
        if OUTPUT.read_text(encoding="utf-8") != text:
            print("CỠ TANK ĐÃ CŨ: chạy lại tools/portrait_fit.py.")
            return 1
    else:
        OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"CỠ TANK XONG: {count} ảnh.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
