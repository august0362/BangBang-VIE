"""Post-chain custom tank asset validation and runtime catalog builder (M11).

Validates original PNG sprite sheets/icons and WAV audio assets without SWF or
Ruffle dependencies, and compiles deterministic battle + UI catalogs ready for
post-chain merging after baseline SHA-256 catalogs load.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
from typing import Any, Iterable, Mapping

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
REQUIRED_ASSET_SPECS: dict[str, dict[str, Any]] = {
    "body": {"kind": "png", "min_cols": 1, "cell": 200, "rows": 8},
    "cannon": {"kind": "png", "min_cols": 1, "cell": 200, "rows": 1},
    "portrait": {"kind": "png", "width": 200, "height": 200},
    "micro": {"kind": "png", "width": 24, "height": 24},
    "skill_basic": {"kind": "png", "width": 50, "height": 50},
    "skill_e": {"kind": "png", "width": 50, "height": 50},
    "skill_r": {"kind": "png", "width": 50, "height": 50},
    "skill_space": {"kind": "png", "width": 50, "height": 50},
    "skill_passive": {"kind": "png", "width": 50, "height": 50},
    "bullet": {"kind": "png", "width": 64, "height": 64},
    "explode": {"kind": "png", "width": 128, "height": 64},
    "fire": {"kind": "wav"},
    "hit": {"kind": "wav"},
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    if len(raw) < 24 or raw[:8] != PNG_SIGNATURE or raw[12:16] != b"IHDR":
        raise ValueError(f"Invalid PNG header: {path}")
    width, height = struct.unpack_from(">II", raw, 16)
    return int(width), int(height)


def default_asset_map() -> dict[str, str]:
    return {
        "body": "assets/body.png",
        "cannon": "assets/cannon.png",
        "portrait": "assets/portrait.png",
        "micro": "assets/micro.png",
        "skill_basic": "assets/skill_basic.png",
        "skill_e": "assets/skill_e.png",
        "skill_r": "assets/skill_r.png",
        "skill_space": "assets/skill_space.png",
        "skill_passive": "assets/skill_passive.png",
        "bullet": "assets/bullet.png",
        "explode": "assets/explode.png",
        "fire": "assets/fire.wav",
        "hit": "assets/hit.wav",
    }


def build_asset_manifest(pkg_dir: Path, tank_manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Build deterministic asset_manifest.json with dimensions and SHA-256 digests."""
    slug = str(tank_manifest["slug"])
    asset_files = tank_manifest.get("assets") or default_asset_map()
    entries: dict[str, dict[str, Any]] = {}
    for key, rel in sorted(asset_files.items()):
        rel_str = str(rel).replace("\\", "/")
        if rel_str.lower().endswith(".swf") or "ruffle" in rel_str.lower():
            raise ValueError(f"Custom asset {key} cannot reference SWF/Ruffle: {rel_str}")
        fpath = (pkg_dir / rel_str).resolve()
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing asset file for {slug}.{key}: {fpath}")
        entry: dict[str, Any] = {
            "logical": f"custom/{slug}/{Path(rel_str).name}",
            "path": rel_str,
            "bytes": fpath.stat().st_size,
            "sha256": sha256_file(fpath),
            "exists": True,
            "status": "ready",
        }
        if fpath.suffix.lower() == ".png":
            w, h = read_png_dimensions(fpath)
            entry["width"] = w
            entry["height"] = h
            if key in ("body", "cannon"):
                entry["framesPerDirection"] = max(1, w // 200)
                entry["gridWidth"] = 200
                entry["gridHeight"] = 200
        entries[key] = entry

    doc = {
        "schemaVersion": 1,
        "slug": slug,
        "tankId": int(tank_manifest["tankId"]),
        "externalId": int(tank_manifest["defaultExternalId"]),
        "assets": entries,
    }
    (pkg_dir / "asset_manifest.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def validate_asset_manifest(
    pkg_dir: Path,
    tank_manifest: Mapping[str, Any],
    asset_manifest: Mapping[str, Any],
) -> list[str]:
    """Verify dimensions, frame layout, file presence, SHA-256 digests, and non-SWF compliance."""
    errors: list[str] = []
    if asset_manifest.get("schemaVersion") != 1:
        errors.append("asset_manifest.schemaVersion must be 1")
    entries = asset_manifest.get("assets") or {}
    pkg_root = pkg_dir.resolve()
    for key, spec in REQUIRED_ASSET_SPECS.items():
        if key not in entries:
            errors.append(f"missing required asset entry: {key}")
            continue
        entry = entries[key]
        rel_str = str(entry.get("path") or "")
        if rel_str.lower().endswith(".swf") or "ruffle" in rel_str.lower():
            errors.append(f"forbidden SWF/Ruffle reference in {key}: {rel_str}")
        fpath = (pkg_dir / rel_str).resolve()
        if not fpath.is_relative_to(pkg_root):
            errors.append(f"path escapes package root for {key}: {rel_str}")
            continue
        if not fpath.is_file():
            errors.append(f"missing file on disk for {key}: {fpath}")
            continue
        actual_sha = sha256_file(fpath)
        if entry.get("sha256") != actual_sha:
            errors.append(f"sha256 mismatch for {key}: manifest={entry.get('sha256')} disk={actual_sha}")
        if spec["kind"] == "png":
            try:
                w, h = read_png_dimensions(fpath)
            except Exception as exc:
                errors.append(f"invalid PNG {key}: {exc}")
                continue
            if "width" in spec and (w != spec["width"] or h != spec["height"]):
                errors.append(f"{key} expected {spec['width']}x{spec['height']}, got {w}x{h}")
            if "cell" in spec:
                cell = spec["cell"]
                rows = spec["rows"]
                if h != cell * rows or w % cell != 0 or w < cell * spec["min_cols"]:
                    errors.append(f"{key} sheet {w}x{h} violates {rows} rows x {cell}px cell grid")
    return errors


def _grid_frames(cols: int, rows: int, cell: int = 200) -> list[dict[str, int]]:
    out: list[dict[str, int]] = []
    idx = 0
    for r in range(rows):
        for c in range(cols):
            out.append(
                {
                    "sx": c * cell,
                    "sy": r * cell,
                    "w": cell,
                    "h": cell,
                    "offsetX": -(cell // 2),
                    "offsetY": -(cell // 2),
                    "sourceFrame": idx,
                }
            )
            idx += 1
    return out


def build_custom_catalogs(
    package_dirs: Iterable[Path],
    *,
    url_prefix: str = "/custom-tanks",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compile validated custom battle + UI catalogs ready for post-chain merging."""
    battle_assets: dict[str, Any] = {}
    battle_tanks: dict[str, Any] = {}
    appearances: dict[str, Any] = {}
    skills: dict[str, Any] = {}
    buffs: dict[str, Any] = {}
    exhibits: dict[str, Any] = {}
    dep_tanks: dict[str, Any] = {}
    runtime_deps: dict[str, dict[str, Any]] = {"skill": {}, "buff": {}, "appearance": {}}
    tank_contracts: dict[str, Any] = {}

    ui_assets: dict[str, Any] = {}
    ui_tanks: dict[str, Any] = {}
    ui_levels: dict[str, Any] = {}
    ui_wizard_tanks: dict[str, Any] = {}
    ui_portraits: dict[str, Any] = {}
    ui_selection_heads: dict[str, Any] = {}
    ui_skills: dict[str, Any] = {}
    ui_recommendations: dict[str, Any] = {}

    for pkg_dir in package_dirs:
        tm_path = pkg_dir / "tank_manifest.json"
        am_path = pkg_dir / "asset_manifest.json"
        if not tm_path.is_file():
            continue
        tm = json.loads(tm_path.read_text(encoding="utf-8"))
        am = json.loads(am_path.read_text(encoding="utf-8")) if am_path.is_file() else build_asset_manifest(pkg_dir, tm)
        errs = validate_asset_manifest(pkg_dir, tm, am)
        if errs:
            raise ValueError(f"Asset validation failed for {pkg_dir}: {errs}")

        slug = str(tm["slug"])
        tid = int(tm["tankId"])
        tid_s = str(tid)
        ext_id = int(tm["defaultExternalId"])
        ext_s = str(ext_id)
        tpl = tm["templates"]
        base_row = dict(tpl["TankBaseTemplate_table.xml"][0])

        pkg_logical_urls: dict[str, dict[str, Any]] = {}
        logical_list: list[str] = []
        for akey, ainfo in am["assets"].items():
            filename = Path(ainfo["path"]).name
            logical = ainfo["logical"]
            url = f"{url_prefix.rstrip('/')}/{slug}/assets/{filename}"
            rec = {
                "logical": logical,
                "url": url,
                "sha256": ainfo["sha256"],
                "bytes": ainfo["bytes"],
                "exists": True,
                "status": "ready",
                **({"width": ainfo["width"], "height": ainfo["height"]} if "width" in ainfo else {}),
            }
            battle_assets[logical] = rec
            ui_assets[logical] = rec
            pkg_logical_urls[akey] = rec
            # Animated menu portraits are loaded on demand by the lobby and garage.
            if not akey.startswith("portrait_"):
                logical_list.append(logical)

        ext_row = dict(tpl["TankExternalTemplate_table.xml"][0])
        body_id = int(ext_row["nBodyId"])
        cannon_id = int(ext_row["nCrenelId"])
        body_rec = pkg_logical_urls["body"]
        cannon_rec = pkg_logical_urls["cannon"]
        body_cols = max(1, int(body_rec.get("width", 200)) // 200)
        cannon_cols = max(1, int(cannon_rec.get("width", 200)) // 200)

        appearances[ext_s] = {
            "externalId": ext_id,
            "raw": ext_row,
            "body": {
                "componentId": body_id,
                "kind": "body",
                "source": dict(body_rec),
                "format": "png-sheet",
                "grid": {"width": 200, "height": 200},
                "offsetX": -100,
                "offsetY": -100,
                "directionLayout": {"mode": "eight-groups", "framesPerDirection": body_cols},
                "animation": {
                    "baseTickMs": 41.67,
                    "idleFrames": [0],
                    "moveFrames": list(range(body_cols)),
                    "rushFrames": list(range(body_cols)),
                },
                "frames": _grid_frames(body_cols, 8, 200),
            },
            "cannon": {
                "componentId": cannon_id,
                "kind": "cannon",
                "source": dict(cannon_rec),
                "format": "png-sheet",
                "grid": {"width": 200, "height": 200},
                "offsetX": -100,
                "offsetY": -100,
                "directionLayout": {"mode": "rotate", "framesPerDirection": cannon_cols},
                "raw": ext_row,
                "frames": _grid_frames(cannon_cols, 1, 200),
            },
        }
        runtime_deps["appearance"][ext_s] = {
            "logicalResources": [body_rec["logical"], cannon_rec["logical"], pkg_logical_urls["micro"]["logical"]],
        }

        skill_icon_by_slot = {
            int(base_row.get("nBullet") or 0): pkg_logical_urls["skill_basic"],
            int(base_row.get("nSkill1") or 0): pkg_logical_urls["skill_e"],
            int(base_row.get("nSkill2") or 0): pkg_logical_urls["skill_space"],
            int(base_row.get("nSkill3") or 0): pkg_logical_urls["skill_r"],
            int(base_row.get("nSkill4") or 0): pkg_logical_urls["skill_passive"],
        }
        skill_ids: list[int] = []
        for srow in tpl.get("SkillTemplate_table.xml", ()):
            sid = int(srow["nId"])
            sid_s = str(sid)
            skill_ids.append(sid)
            icon_rec = pkg_logical_urls.get(srow.get("customIcon")) or skill_icon_by_slot.get(sid, pkg_logical_urls["skill_basic"])
            merged_skill = dict(srow)
            merged_skill["asset"] = dict(icon_rec)
            merged_skill["logical"] = icon_rec["logical"]
            skills[sid_s] = merged_skill
            ui_skills[sid_s] = {
                **merged_skill, "nId": sid, "skillId": sid, "level": 1,
                "icon": icon_rec["logical"], "name": srow.get("szName") or "",
                "description": srow.get("szDesc") or "", "description2": srow.get("szDesc2") or "",
                "cooldownMs": int(srow.get("iCoolTime") or 0), "mpCost": int(srow.get("iMpCost") or 0),
            }
            runtime_deps["skill"][sid_s] = {"logicalResources": [icon_rec["logical"], pkg_logical_urls["fire"]["logical"]]}

        buff_ids: list[int] = []
        for brow in tpl.get("BuffTemplate_table.xml", ()):
            bid = int(brow["nBuffId"])
            bid_s = str(bid)
            buff_ids.append(bid)
            merged_buff = dict(brow)
            merged_buff["asset"] = dict(pkg_logical_urls["skill_passive"])
            merged_buff["logical"] = pkg_logical_urls["skill_passive"]["logical"]
            buffs[bid_s] = merged_buff
            runtime_deps["buff"][bid_s] = {"logicalResources": [pkg_logical_urls["skill_passive"]["logical"]]}

        for erow in tpl.get("BulletExhibit_table.xml", ()):
            eid = int(erow["nBulletId"])
            bullet = pkg_logical_urls[erow.get("customBullet", "bullet")]
            explode = pkg_logical_urls[erow.get("customExplode", "explode")]
            exhibits[str(eid)] = {
                **dict(erow),
                "resources": {
                    "szBulletImage": dict(bullet),
                    "szExplodeFileName": dict(explode),
                    "szFireSound": dict(pkg_logical_urls["fire"]),
                    "szExplodeSound": dict(pkg_logical_urls["hit"]),
                },
                "bulletAsset": dict(bullet),
                "explodeAsset": dict(explode),
                "fireSoundAsset": dict(pkg_logical_urls["fire"]),
                "explodeSoundAsset": dict(pkg_logical_urls["hit"]),
            }

        battle_tanks[tid_s] = {
            "tankId": tid,
            "name": str(tm["name"]),
            "base": base_row,
            "hudIcon": dict(pkg_logical_urls["micro"]),
            "supportedSkinIds": [],
            "baseExternalByLevel": {str(lv): ext_id for lv in range(1, 7)},
            "botExternalByLevel": {str(lv): ext_id for lv in range(1, 7)},
        }
        dep_tanks[tid_s] = {
            "baseByExternal": {
                ext_s: {
                    "tankId": tid,
                    "externalId": ext_id,
                    "kind": "base",
                    "nativeSupport": "ready",
                    "typedIds": {
                        "skill": skill_ids,
                        "buff": buff_ids,
                        "appearance": [ext_id],
                    },
                    "logicalResources": logical_list,
                }
            },
            "skins": {},
        }
        tank_contracts[tid_s] = {
            "tankId": tid,
            "borrowableE": bool(tm.get("borrowableE", True)),
            "skillSelectionTypes": tm.get("skillSelectionTypes") or {
                str(srow["nId"]): int(srow.get("iSType", 1))
                for srow in tpl.get("SkillTemplate_table.xml", ())
            },
            "stunSkillIds": list(tm.get("stunSkillIds") or ()),
        }

        micro_rec = pkg_logical_urls["micro"]
        port_rec = pkg_logical_urls["portrait"]
        if tm.get("garage"):
            ui_wizard_tanks[tid_s] = dict(tm["garage"])
        ui_tanks[tid_s] = {
            "tankId": tid,
            "name": str(tm["name"]),
            "type": int(base_row.get("nClassification", 1)),
            "classification": int(base_row.get("nClassification", 1)),
            "sortValue": 900 + (tid % 100),
            "microIcon": micro_rec["logical"],
            "icon": dict(micro_rec),
            "description": str(base_row.get("szDescription") or tm["name"]),
            "nativeTips": base_row.get("szTips") or "",
            "nativeStory": base_row.get("szDesc") or "",
            "nativeName": str(tm["name"]),
            "deferred": False,
            "custom": True,
            "devOnly": bool(tm.get("devOnly", False)),
            "skills": {
                f"nSkill{i}": int(base_row.get(f"nSkill{i}") or 0)
                for i in range(1, 6)
            },
        }
        upgrades = {int(row["nLevel"]): row for row in tpl.get("TankUpTemplate_table.xml", ())}
        for lv in range(1, 7):
            row = upgrades.get(lv, {})
            ui_levels[f"{tid}:{lv}"] = {
                "tankId": tid, "level": lv, "externalId": ext_id, "defaultExternal": ext_id,
                "stats": {key: int(row[key]) for key in (
                    "iHp", "iAttack", "iEgAtk", "iArmor", "iEgArmor", "iCentesis", "iEgCtsis",
                    "iFireInterv", "iSpeed", "iMp", "iMpRecover", "iMpRecInterv", "nFireRange",
                ) if row.get(key) not in (None, "")},
            }
        ui_portraits[ext_s] = {
            "externalId": ext_id,
            "nBodyId": body_id,
            "componentId": body_id,
            "logical": port_rec["logical"],
            "defaultSize": 200,
            "scale": 1.0,
            "source": dict(port_rec),
            "asset": dict(port_rec),
            "status": "ready",
        }
        ui_selection_heads[ext_s] = {
            **dict(port_rec),
            "stillUrl": port_rec["url"],
            "width": 200,
            "height": 200,
        }
        for rmd in tpl.get("CrystalTankRmdTemplate_table.xml", ()):
            ui_recommendations[tid_s] = [int(v) for v in str(rmd.get("szRmdCrystal", "")).split("|") if v]

    battle_catalog = {
        "schemaVersion": 1,
        "assets": battle_assets,
        "tanks": battle_tanks,
        "bindings": {
            "appearances": appearances,
            "skills": skills,
            "buffs": buffs,
            "exhibits": exhibits,
        },
        "dependencyManifests": {
            "tanks": dep_tanks,
            "runtime": runtime_deps,
        },
        "tankContracts": tank_contracts,
    }
    ui_catalog = {
        "schemaVersion": 1,
        "assets": ui_assets,
        "tanks": ui_tanks,
        "levels": ui_levels,
        "wizardTanks": ui_wizard_tanks,
        "portraits": ui_portraits,
        "selectionHeads": ui_selection_heads,
        "skills": ui_skills,
        "recommendations": ui_recommendations,
        "tankContracts": tank_contracts,
    }
    return battle_catalog, ui_catalog
