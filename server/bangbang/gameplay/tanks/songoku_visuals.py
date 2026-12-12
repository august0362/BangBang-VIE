"""Songoku V2 bindings for the existing organized asset resolver."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from bangbang.gameplay.tanks.custom_assets import read_png_dimensions
from bangbang.gameplay.tanks.songoku_data import FORMS as COMBAT_FORMS, MUZZLE_DISTANCE, SSJ4_IMPACT_VISUAL_SCALE

PACKAGE_MANIFEST = "rework_asset_manifest.json"
PACKAGE_MANIFEST_SHA256 = "4b7b8a7aef4a9ae65bb8c993626c86973e97d5de8679de0343c8bec9e909da4a"
FORMS = ("base", "ssj1", "ssj2", "ssj3", "ssj4")


def verified_manifest(raw: bytes) -> dict:
    if hashlib.sha256(raw).hexdigest() != PACKAGE_MANIFEST_SHA256:
        raise ValueError("Songoku V2 manifest SHA-256 mismatch")
    return json.loads(raw)


def build_songoku_visuals(tank_dir: Path) -> dict | None:
    manifest_path = tank_dir / PACKAGE_MANIFEST
    if not manifest_path.is_file():
        return None
    review = verified_manifest(manifest_path.read_bytes())
    files = {}
    for entry in review["newFiles"]:
        path = tank_dir / entry["path"]
        contents = path.read_bytes()
        if len(contents) != entry["bytes"] or hashlib.sha256(contents).hexdigest() != entry["sha256"]:
            raise ValueError(f"Songoku V2 asset SHA-256 mismatch: {entry['path']}")
        files[entry["path"]] = (entry, contents)

    def image(path: str) -> dict:
        record = files[path][0]
        width, height = read_png_dimensions(tank_dir / path)
        return {
            "url": f"/organized-assets/tanks/songoku/{path}",
            "sha256": record["sha256"], "bytes": record["bytes"],
            "width": width, "height": height, "exists": True, "logical": f"songoku/v2/{path}",
        }

    def frames(raw: list[dict], source: dict) -> list[dict]:
        result = []
        for frame in raw:
            x, y, w, h = (frame[key] for key in ("sx", "sy", "w", "h"))
            if not (0 <= x < x + w <= source["width"] and 0 <= y < y + h <= source["height"]):
                raise ValueError(f"Songoku V2 frame is outside its sheet: {source['url']}")
            result.append({k: frame[k] for k in ("sx", "sy", "w", "h", "offsetX", "offsetY")})
        return result

    def part(path: str, kind: str) -> dict:
        meta = json.loads(files[path.removesuffix(".png") + ".meta.json"][1])
        source = image(path)
        return {
            "kind": kind, "format": "png-sheet", "source": source,
            "directionLayout": meta["directionLayout"], "animation": meta["animation"],
            "frames": frames(meta["frames"], source),
        }

    def sequence(path: str) -> dict:
        meta = json.loads(files[path][1])
        derived = meta["derived"]
        source = image(derived["asset"]["url"])
        return {
            "asset": source, "source": source, "frames": frames(derived["frames"], source),
            "frameMs": 1000 / derived["headerFps"], "loop": meta["previewLoop"],
            "derived": {"autoCenterOffset": derived["autoCenterOffset"]},
        }

    stages = [
        {**visual, "beamWidth": form[2], "beamRange": form[3], "basicProjectileVisualScale": form[5]}
        for visual, form in zip(review["stageVisualParameters"], COMBAT_FORMS, strict=True)
    ]
    stages[-1]["impactVisualScale"] = SSJ4_IMPACT_VISUAL_SCALE
    return {
        "appearances": {
            external: {
                form: {kind: part(path, kind) for kind, path in parts.items()}
                for form, parts in variants.items()
            }
            for external, variants in review["appearanceVariants"].items()
        },
        "auras": [sequence(aura["metadata"]) for aura in review["auraReplacementCandidates"]],
        "beam": {phase: sequence(path) for phase, path in review["newSpace"]["sequences"].items()},
        "icons": [{slot: image(path) for slot, path in review["stageIcons"][form].items()} for form in FORMS],
        "stages": stages,
        "muzzles": MUZZLE_DISTANCE,
    }
