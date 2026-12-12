"""Validate and bind the approved Luffy files through organized assets."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from struct import unpack_from

from bangbang.gameplay.tanks.custom_assets import PNG_SIGNATURE

PACKAGE_MANIFEST = "rework_manifest.json"
MANIFEST_SHA256 = "aac41dee6e7ebd121d30f7af3e0e8a8cd17b9bc816de846770a5582aa61e5a67"
METADATA_SHA256 = "3950163242ec94d9e7d9155dd2e1d1b904f2658dc2c53752011e67a02e896a0c"
FORMS = ("base", "gear_2", "gear_3", "gear_4")
APPEARANCES = (313, 314, 315)


def package_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value or path.as_posix() != value:
        raise ValueError(f"Invalid Luffy asset path: {value}")
    return value


def verified_manifest(raw: bytes) -> dict:
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise ValueError("Luffy V2 manifest SHA-256 mismatch")
    manifest = json.loads(raw)
    if manifest["tankId"] != 10000046 or tuple(manifest["forms"]) != FORMS:
        raise ValueError("Invalid Luffy V2 vehicle or forms")
    return manifest


def compile_luffy_visuals(review, legacy, read) -> dict:
    appearances = legacy["appearances"]
    if legacy["tankId"] != 10000046 or (appearances["default"], *appearances["skins"]) != APPEARANCES:
        raise ValueError("Luffy V2 does not match the organized legacy appearances")
    metadata = {
        path: read(path)
        for path in sorted(package_path(entry["metaPath"]) for entry in review["newAssets"])
    }
    if hashlib.sha256(b"".join(metadata.values())).hexdigest() != METADATA_SHA256:
        raise ValueError("Luffy V2 animation metadata SHA-256 mismatch")
    forms = {form: {} for form in FORMS}
    images = {}
    extents = {entry["path"]: entry["after"] for entry in review["v3VisualAdjustments"]}
    for entry in review["newAssets"]:
        path = package_path(entry["path"])
        if path in images:
            raise ValueError(f"Duplicate Luffy V2 binding: {path}")
        data = read(path)
        if (len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]
                or not data.startswith(PNG_SIGNATURE)):
            raise ValueError(f"Luffy V2 asset hash or format mismatch: {path}")
        width, height = unpack_from(">II", data, 16)
        if (width, height) != (entry["width"], entry["height"]):
            raise ValueError(f"Luffy V2 image size mismatch: {path}")
        source = {"url": f"/organized-assets/tanks/luffy/{path}", "sha256": entry["sha256"],
                  "bytes": len(data), "width": width, "height": height, "exists": True,
                  "logical": f"luffy/v2/{path}"}
        images[path] = source
        meta = json.loads(metadata[entry["metaPath"]])
        if meta["organizedFiles"] != [path]:
            raise ValueError(f"Invalid Luffy V2 metadata source: {path}")
        derived = meta.get("derived")
        frames = (derived or meta).get("frames", [])
        for frame in frames:
            x, y, w, h = (frame[field] for field in ("sx", "sy", "w", "h"))
            if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
                raise ValueError(f"Luffy V2 frame is outside its sheet: {path}")
        role = entry["role"]
        if role in ("body", "cannon"):
            layout = meta["directionLayout"]
            expected = ("eight-groups", 48) if role == "body" else ("rotate", 1)
            if (layout["mode"], len(frames)) != expected or [f["sourceFrame"] for f in frames] != list(range(len(frames))):
                raise ValueError(f"Unexpected Luffy V2 direction layout: {path}")
            value = {"kind": role, "format": "png-sheet", "source": source, "frames": frames,
                     "directionLayout": layout, "animation": meta["animation"]}
        elif derived:
            if derived["headerFps"] != 24 or derived["rootFrameCount"] != len(frames):
                raise ValueError(f"Unexpected Luffy V2 animation timing: {path}")
            value = {"asset": source, "source": source, "frames": frames, "frameMs": 1000 / 24,
                     "extent": extents.get(path)}
        elif role in ("basic_attack", "haki_basic_attack"):
            value = {"asset": source, "source": source, "frameMs": 1000 / 24,
                     "frames": [{"sx": 0, "sy": 0, "w": width, "h": height,
                                 "offsetX": -(width // 2), "offsetY": -(height // 2)}]}
        else:
            continue
        if role in forms[entry["form"]]:
            raise ValueError(f"Duplicate Luffy V2 form role: {entry['form']}/{role}")
        forms[entry["form"]][role] = value
    passive = legacy["assets"]["skills.passive_rubber_body_passive.icon"]
    path = package_path(passive["path"])
    if hashlib.sha256(read(path)).hexdigest() != passive["sha256"]:
        raise ValueError("Luffy legacy passive icon SHA-256 mismatch")
    images[path] = {"url": f"/organized-assets/tanks/luffy/{path}", "sha256": passive["sha256"],
                    "width": passive["width"], "height": passive["height"], "bytes": passive["bytes"],
                    "exists": True}
    return {
        "appearances": list(APPEARANCES),
        "forms": [forms[form] for form in FORMS],
        "icons": [{key: images[package_path(path)] if path else None
                   for key, path in review["iconBindings"][form].items()} for form in FORMS],
        "timing": [review["visualTiming"][form] for form in FORMS],
    }


def build_luffy_visuals(tank_dir: Path) -> dict | None:
    marker = tank_dir / PACKAGE_MANIFEST
    if not marker.is_file():
        return None
    root = tank_dir.resolve()

    def read(path):
        file = (root / package_path(path)).resolve()
        if not file.is_relative_to(root):
            raise ValueError(f"Luffy V2 asset is outside its tank directory: {path}")
        return file.read_bytes()

    return compile_luffy_visuals(
        verified_manifest(read(PACKAGE_MANIFEST)), json.loads(read("manifest.json")), read,
    )
