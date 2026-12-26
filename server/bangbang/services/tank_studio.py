"""Developer-only Tank Studio backend service & isolated practice sandbox (M11.5 Phase 3).

Reads organized semantic asset manifests (``assets/tanks/``), read-only SQLite
template tables via ``template_repo``, and live ``REGISTRY`` / custom package
definitions without mutating ``data/bangbang.sqlite3`` or importing offline
``tools/``. Disabled by default unless ``BB_ENABLE_TANK_STUDIO=1`` or the
explicit ``--enable-tank-studio`` CLI flag is active.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import importlib
import ipaddress
import json
import math
import os
from pathlib import Path
import random
import re
import struct
import threading
import time
from typing import Any, Mapping
import uuid

from bangbang.application.paths import ASSETS_DIR, DATA_DIR, HTML5_ASSETS_DIR, LOCALE_CATALOG_PATH
from bangbang.engine.battle_runtime import BattleArena, tank_action_classes
from bangbang.engine.combat_math import D, cooldown_ms
from bangbang.engine.geometry import BattleMap
from bangbang.engine.headless import VirtualClock
from bangbang.engine.ruleset import normalize_actor_info
from bangbang.gameplay.tanks.custom_assets import read_png_dimensions, sha256_file
from bangbang.gameplay.tanks.registry import CUSTOM_REGISTRY_FILE, CUSTOM_TANKS_DIR, REGISTRY
from bangbang.gameplay.tanks.semantic_assets import resolve_organized_asset_path
from bangbang.gameplay.tanks.songoku_data import BASIC, BEAM, BURST, EVOLUTION, PASSIVE, SKILL_TEXT, TANK_ID, TELEPORT, studio_skill_row
from bangbang.gameplay.tanks import luffy_data
from bangbang.persistence import template_repo

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_SAFE_SLUG = re.compile(r"^[a-z0-9_]+$")
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_AUDIO_EXTS = frozenset({".wav", ".mp3", ".ogg"})
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
_CUSTOM_MEDIA_EXTS = _AUDIO_EXTS | _IMAGE_EXTS
_CLI_ENABLED = False

_SKILL_TARGET_LABELS: dict[int, str] = {
    0: "Self / Immediate AoE",
    1: "Direction / Ground Skillshot",
    2: "Cone / Sector Aim",
    3: "Targeted Actor",
    4: "Toggle / Special State",
    5: "Line / Channel",
    6: "Perpendicular / Wall Aim",
    7: "Charge / Release",
    8: "Aura / Passive Trigger",
    9: "Detonate / Recast",
    10: "Ground Target Point",
    11: "Ground AoE / Dash Point",
    12: "Special Cast",
    13: "Summon Command",
    14: "Fixed Point / Recast",
}


_COLOR_TAG_RE = re.compile(r"#COLOR_[0-9A-Za-z]+¬?_")
_END_TAG_RE = re.compile(r"_END#")
_ENTER_TAG_RE = re.compile(r"#ENTER#")
_EN_ER_RE = re.compile(r"#EN_([^#]+)_ER#")


@lru_cache(maxsize=1)
def _locale_catalog() -> dict[str, Any]:
    try:
        data = json.loads(LOCALE_CATALOG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schemaVersion") == 1 and data.get("locale") == "vi-VN":
            return data
    except Exception:
        pass
    return {}


def _clean_bb_markup(text: Any) -> str:
    raw = str(text or "")
    if not raw:
        return ""
    cleaned = _COLOR_TAG_RE.sub("", raw)
    cleaned = _END_TAG_RE.sub("", cleaned)
    cleaned = _ENTER_TAG_RE.sub(" ", cleaned)
    cleaned = _EN_ER_RE.sub(r"\1", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _translate_exact(text: Any) -> str:
    raw = str(text or "")
    if not raw:
        return ""
    trans = _locale_catalog().get("translations") or {}
    val = trans.get(raw)
    return val if isinstance(val, str) and val else raw


def _localize_skill(skill_id: int, srow: Mapping[str, Any] | None) -> tuple[str, str]:
    if skill_id in SKILL_TEXT:
        return SKILL_TEXT[skill_id]
    row = srow or {}
    loc = _locale_catalog()
    scoped_row = ((loc.get("scoped") or {}).get("battle") or {}).get("skills", {}).get(str(skill_id))
    raw_name = str(row.get("szName") or "")
    vi_name = ""
    if isinstance(scoped_row, Mapping):
        entry = scoped_row.get("szName")
        if isinstance(entry, Mapping) and entry.get("source") == raw_name and isinstance(entry.get("text"), str):
            vi_name = entry["text"]
    if not vi_name and raw_name:
        vi_name = _translate_exact(raw_name)
    if not vi_name:
        vi_name = f"Kỹ năng {skill_id}" if skill_id > 0 else "Kỹ năng"

    vi_desc = ""
    for col in ("szDesc2", "szDesc"):
        raw_desc = str(row.get(col) or "")
        if not raw_desc:
            continue
        candidate = ""
        if isinstance(scoped_row, Mapping):
            entry = scoped_row.get(col)
            if isinstance(entry, Mapping) and entry.get("source") == raw_desc and isinstance(entry.get("text"), str):
                candidate = entry["text"]
        if not candidate:
            candidate = _translate_exact(raw_desc)
        vi_desc = _clean_bb_markup(candidate)
        if vi_desc:
            break
    return vi_name, vi_desc


def _localize_buff(buff_id: int, brow: Mapping[str, Any] | None) -> tuple[str, str]:
    row = brow or {}
    loc = _locale_catalog()
    scoped_row = ((loc.get("scoped") or {}).get("battle") or {}).get("buffs", {}).get(str(buff_id))

    raw_name = str(row.get("szBuffName") or "")
    vi_name = ""
    if isinstance(scoped_row, Mapping):
        entry = scoped_row.get("szBuffName")
        if isinstance(entry, Mapping) and entry.get("source") == raw_name and isinstance(entry.get("text"), str):
            vi_name = entry["text"]
    if not vi_name and raw_name:
        vi_name = _translate_exact(raw_name)
    vi_name = _clean_bb_markup(vi_name) or (f"Buff {buff_id}" if buff_id > 0 else "Buff")

    raw_desc = str(row.get("szBuffDesc") or "")
    vi_desc = ""
    if raw_desc:
        if isinstance(scoped_row, Mapping):
            entry = scoped_row.get("szBuffDesc")
            if isinstance(entry, Mapping) and entry.get("source") == raw_desc and isinstance(entry.get("text"), str):
                vi_desc = entry["text"]
        if not vi_desc:
            vi_desc = _translate_exact(raw_desc)
        vi_desc = _clean_bb_markup(vi_desc)
    return vi_name, vi_desc


def _resolve_legacy_portrait_url(slug: str, base_assets: Path, manifest: Mapping[str, Any] | None = None) -> str | None:
    for rel_cand in (
        f"tanks/{slug}/portraits/default.png",
        f"tanks/{slug}/portraits/selection_head.png",
    ):
        if (base_assets / rel_cand).is_file():
            return "/organized-assets/" + rel_cand

    man = manifest if isinstance(manifest, Mapping) else _load_json(base_assets / "tanks" / slug / "manifest.json")
    raw_assets = man.get("assets") if isinstance(man, Mapping) else None
    if isinstance(raw_assets, Mapping):
        candidates: list[tuple[int, int, str]] = []
        for skey, entry in raw_assets.items():
            if not isinstance(entry, Mapping):
                continue
            is_portrait = skey.endswith(".portrait")
            is_sel_head = skey.endswith(".selection_head")
            if not (is_portrait or is_sel_head):
                continue
            repo_path = str(entry.get("repoPath") or "").replace("\\", "/").lstrip("/")
            if not repo_path.startswith("assets/"):
                continue
            fname = Path(repo_path).name.lower()
            if "part_" in fname or not fname.endswith((".png", ".jpg", ".jpeg", ".webp")):
                continue
            rel = repo_path[len("assets/"):]
            disk_path = (base_assets / rel).resolve()
            if not disk_path.is_relative_to(base_assets) or not disk_path.is_file():
                continue
            w = _safe_int(entry.get("width"))
            h = _safe_int(entry.get("height"))
            if (w <= 0 or h <= 0) and disk_path.suffix.lower() == ".png":
                try:
                    w, h = read_png_dimensions(disk_path)
                except Exception:
                    w, h = 0, 0
            if w > 512 or h > 512:
                continue
            kind_rank = 0 if is_portrait else 1
            square_rank = 0 if (w > 0 and w == h) else 1
            candidates.append((kind_rank, square_rank, rel))
        if candidates:
            candidates.sort()
            return "/organized-assets/" + candidates[0][2]

    minimap_rel = f"tanks/{slug}/portraits/minimap.png"
    if (base_assets / minimap_rel).is_file():
        return "/organized-assets/" + minimap_rel
    return None


def _skill_icons_from_manifest(
    organized_manifest: Mapping[str, Any] | None,
    slug: str,
    origin: str,
    slot_candidates: list[tuple[str, int | None, int]],
) -> dict[int, str]:
    icon_urls_by_skill: dict[int, str] = {}
    if organized_manifest and isinstance(organized_manifest.get("assets"), Mapping):
        for skey, a_entry in organized_manifest["assets"].items():
            if not isinstance(a_entry, Mapping):
                continue
            rt = str(a_entry.get("runtimeTarget") or "")
            if skey.endswith(".icon") and (rt.startswith("skill_icon:") or rt.startswith("ui_skill:")):
                repo_path = str(a_entry.get("repoPath") or "")
                if "offline_empty_skill" in repo_path:
                    continue
                sid = _safe_int(rt.split(":")[1])
                u = _organized_url_for_entry(a_entry)
                if sid > 0 and u and "offline_empty_skill" not in u:
                    icon_urls_by_skill[sid] = u
    elif origin == "original":
        slot_asset_map = {
            0: "skill_basic.png",
            1: "skill_e.png",
            2: "skill_space.png",
            10: "skill_r.png",
            None: "skill_passive.png",
        }
        for _sname, snum, sid in slot_candidates:
            if sid > 0 and snum in slot_asset_map:
                icon_urls_by_skill[sid] = f"/api/dev/tank-studio/custom-asset/{slug}/{slot_asset_map[snum]}"
    return icon_urls_by_skill


def set_cli_enabled(enabled: bool = True) -> None:
    """Explicitly enable Tank Studio for the current local server process."""
    global _CLI_ENABLED
    _CLI_ENABLED = bool(enabled)


def is_enabled() -> bool:
    """Return True only when explicitly enabled via CLI flag or env flag."""
    if _CLI_ENABLED:
        return True
    raw = os.environ.get("BB_ENABLE_TANK_STUDIO", "").strip().lower()
    return raw in _TRUTHY


def is_loopback(address: str | None) -> bool:
    """Return True only for IPv4/IPv6 loopback client addresses."""
    if not address:
        return False
    host = address.split("%", 1)[0].strip()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback
    return ip.is_loopback


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _table_row_safe(filename: str, **where: Any) -> dict[str, str] | None:
    try:
        return template_repo.table_row_ro(filename, **where)
    except Exception:
        return None


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _custom_registry_entries() -> list[dict[str, Any]]:
    doc = _load_json(CUSTOM_REGISTRY_FILE)
    if not doc:
        return []
    entries: list[dict[str, Any]] = []
    for item in doc.get("tanks") or ():
        if isinstance(item, Mapping) and item.get("slug"):
            entries.append(dict(item))
    return entries


def _organized_url_for_entry(entry: Mapping[str, Any]) -> str | None:
    repo_path = str(entry.get("repoPath") or "").replace("\\", "/").lstrip("/")
    if repo_path.startswith("assets/tanks/") or repo_path.startswith("assets/shared/"):
        return "/organized-assets/" + repo_path[len("assets/"):]
    return None


def _asset_group_for_entry(skey: str, category: str, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if category == "audio" or ext in _AUDIO_EXTS:
        return "audio"
    if category == "portraits" or skey.endswith((".portrait", ".micro", ".selection_head", ".shop_thumb")):
        return "portraits"
    if skey in ("body.default", "body.cannon", "body.engine") or category == "appearance_default":
        return "body_cannon"
    if category in ("appearance_skin", "appearance_level_look", "appearance_transform") or skey.startswith("appearances."):
        return "appearances"
    if skey.startswith("skills.basic"):
        return "basic_attack"
    if skey.startswith("skills.passive"):
        return "passive"
    if category == "projectiles" or ".bullet" in skey:
        return "projectiles"
    if skey.startswith("skills."):
        return "skills"
    if category in ("buffs", "effects", "summons", "scene_items") or skey.startswith(("buffs.", "summons.", "scene_items.", "effects.")):
        return "buffs_effects"
    return "other"


def _media_kind(path_or_url: str) -> str:
    ext = Path(path_or_url.split("?", 1)[0]).suffix.lower()
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _IMAGE_EXTS:
        return "image"
    return "other"


def _load_meta_for_organized(entry: Mapping[str, Any], slug: str, assets_root: Path) -> dict[str, Any] | None:
    meta_rel = entry.get("metaPath")
    if not meta_rel:
        return None
    root_resolved = assets_root.resolve()
    cand = (assets_root / "tanks" / slug / str(meta_rel)).resolve()
    if cand.is_file() and cand.is_relative_to(root_resolved):
        return _load_json(cand)
    repo_path = str(entry.get("repoPath") or "").replace("\\", "/").lstrip("/")
    if repo_path.startswith("assets/"):
        fallback = (assets_root / repo_path[len("assets/"):]).resolve().with_suffix(".meta.json")
        if fallback.is_file() and fallback.is_relative_to(root_resolved):
            return _load_json(fallback)
    return None


def _parse_runtime_id(runtime_target: str) -> str:
    parts = str(runtime_target or "").split(":")
    return parts[1] if len(parts) >= 2 else ""


def _custom_manifest_pair(slug: str) -> tuple[Path | None, dict[str, Any] | None, dict[str, Any] | None]:
    if not _SAFE_SLUG.fullmatch(slug):
        return None, None, None
    pkg_dir = (CUSTOM_TANKS_DIR / slug).resolve()
    if not pkg_dir.is_relative_to(CUSTOM_TANKS_DIR.resolve()) or not pkg_dir.is_dir():
        return None, None, None
    return pkg_dir, _load_json(pkg_dir / "tank_manifest.json"), _load_json(pkg_dir / "asset_manifest.json")


def resolve_custom_preview_asset(slug: str, filename: str) -> Path | None:
    """Resolve a validated media file inside a registered custom tank package."""
    if not _SAFE_SLUG.fullmatch(slug) or not _SAFE_FILENAME.fullmatch(filename):
        return None
    if filename.lower().endswith(".swf") or "ruffle" in filename.lower():
        return None
    allowed_slugs = {str(e["slug"]) for e in _custom_registry_entries()}
    allowed_slugs.update(d.slug for d in REGISTRY.custom_definitions() if d.slug)
    if slug not in allowed_slugs:
        return None
    pkg_dir = (CUSTOM_TANKS_DIR / slug).resolve()
    assets_dir = (pkg_dir / "assets").resolve()
    target = (assets_dir / filename).resolve()
    if not target.is_relative_to(assets_dir) or not target.is_file() or target.is_symlink():
        return None
    if target.suffix.lower() not in _CUSTOM_MEDIA_EXTS:
        return None
    return target


def list_tanks(*, assets_root: Path | None = None) -> dict[str, Any]:
    """Return sorted tank summary rows combining REGISTRY + custom registry metadata."""
    base_assets = (assets_root or ASSETS_DIR).resolve()
    tanks_dir = base_assets / "tanks"
    index_doc = _load_json(tanks_dir / "index.json") or {}
    index_by_id: dict[int, Mapping[str, Any]] = {}
    for item in index_doc.get("tanks") or ():
        if isinstance(item, Mapping) and "tankId" in item:
            index_by_id[int(item["tankId"])] = item

    custom_reg_by_slug = {str(e["slug"]): e for e in _custom_registry_entries()}
    live_custom_ids = {d.tank_id for d in REGISTRY.custom_definitions()}
    rows: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    for defn in REGISTRY.all_definitions():
        seen_ids.add(defn.tank_id)
        idx_entry = index_by_id.get(defn.tank_id, {})
        unresolved = int(idx_entry.get("unresolvedCount") or 0)
        if defn.origin == "legacy":
            has_manifest = (tanks_dir / defn.slug / "manifest.json").is_file()
            val_status = "error" if not has_manifest else ("warn" if unresolved > 0 else "ok")
        else:
            _, t_man, a_man = _custom_manifest_pair(defn.slug)
            has_manifest = bool(t_man and a_man)
            val_status = "ok" if has_manifest else "error"

        portrait_url = None
        if defn.origin == "legacy" and defn.slug:
            portrait_url = _resolve_legacy_portrait_url(defn.slug, base_assets)
        elif defn.package_dir is not None:
            portrait_url = f"/api/dev/tank-studio/custom-asset/{defn.slug}/portrait.png"

        status = defn.status
        if defn.origin == "original":
            status = "custom"

        rows.append(
            {
                "tankId": int(defn.tank_id),
                "slug": defn.slug,
                "name": defn.name,
                "origin": defn.origin,
                "status": status,
                "retired": defn.status == "retired",
                "devOnly": bool(defn.dev_only),
                "enabled": True,
                "selectable": bool(defn.selectable),
                "botCompatible": bool(defn.bot_compatible),
                "role": defn.role,
                "school": defn.school,
                "defaultExternalId": int(defn.default_external_id),
                "portraitUrl": portrait_url,
                "totalAssets": int(idx_entry.get("totalAssets") or 0),
                "sharedAssets": int(idx_entry.get("sharedAssets") or 0),
                "unresolvedCount": unresolved,
                "validationStatus": val_status,
                "practiceSupported": True,
            }
        )

    # Also list disabled/dev-only custom packages for inspection without activating them in REGISTRY.
    for slug, reg_entry in sorted(custom_reg_by_slug.items()):
        tid = int(reg_entry.get("tankId") or 0)
        if tid in seen_ids:
            continue
        pkg_dir, t_man, a_man = _custom_manifest_pair(slug)
        if not t_man:
            continue
        seen_ids.add(tid)
        rows.append(
            {
                "tankId": tid,
                "slug": slug,
                "name": str(t_man.get("name") or slug),
                "origin": "original",
                "status": "custom_disabled",
                "retired": False,
                "devOnly": bool(reg_entry.get("devOnly", t_man.get("devOnly", True))),
                "enabled": False,
                "selectable": False,
                "botCompatible": False,
                "role": str(t_man.get("role") or "fighter"),
                "school": str(t_man.get("school") or "physical"),
                "defaultExternalId": int(t_man.get("defaultExternalId") or 0),
                "portraitUrl": f"/api/dev/tank-studio/custom-asset/{slug}/portrait.png",
                "totalAssets": len((a_man or {}).get("assets") or {}),
                "sharedAssets": 0,
                "unresolvedCount": 0,
                "validationStatus": "ok" if a_man else "warn",
                "practiceSupported": tid in live_custom_ids,
            }
        )

    rows.sort(key=lambda r: (0 if r["origin"] == "legacy" else 1, r["tankId"]))
    counts = {
        "active": sum(1 for r in rows if r["origin"] == "legacy" and not r["retired"]),
        "retired": sum(1 for r in rows if r["origin"] == "legacy" and r["retired"]),
        "custom": sum(1 for r in rows if r["origin"] == "original"),
        "total": len(rows),
    }
    return {
        "schemaVersion": 1,
        "counts": counts,
        "devFixturesEnabled": os.environ.get("BB_ENABLE_DEV_FIXTURES", "").strip().lower() in _TRUTHY,
        "organizedMode": os.environ.get("BB_ORGANIZED_ASSETS_MODE", "").strip().lower() or "overrides",
        "tanks": rows,
    }


def _inspect_skills_and_stats(tank_id: int, slug: str, *, origin: str, custom_manifest: Mapping[str, Any] | None, organized_manifest: Mapping[str, Any] | None) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    base_row: dict[str, Any] | None = None
    up_row: dict[str, Any] | None = None
    custom_skills: dict[int, Mapping[str, Any]] = {}
    if custom_manifest and isinstance(custom_manifest.get("templates"), Mapping):
        tpls = custom_manifest["templates"]
        base_list = tpls.get("TankBaseTemplate_table.xml") or []
        if base_list:
            base_row = dict(base_list[0])
        up_list = tpls.get("TankUpTemplate_table.xml") or []
        up_row = next((dict(r) for r in up_list if _safe_int(r.get("nLevel")) == 5), dict(up_list[0]) if up_list else None)
        for srow in tpls.get("SkillTemplate_table.xml") or []:
            if "nId" in srow:
                custom_skills[_safe_int(srow["nId"])] = srow
    else:
        base_row = _table_row_safe("TankBaseTemplate_table.xml", nTankId=tank_id)
        up_row = _table_row_safe("TankUpTemplate_table.xml", nTankId=tank_id, nLevel=5) or _table_row_safe("TankUpTemplate_table.xml", nTankId=tank_id, nLevel=1)

    classes = tank_action_classes()
    act_cls = classes.get(tank_id)
    if act_cls is None and custom_manifest:
        mod_path = str(custom_manifest.get("modulePath") or "")
        cls_name = str(custom_manifest.get("className") or "")
        if mod_path.startswith("bangbang.gameplay.tanks.custom.") and cls_name:
            try:
                act_cls = getattr(importlib.import_module(mod_path), cls_name, None)
            except Exception:
                act_cls = None
    has_mp_bar = bool(getattr(act_cls, "HAS_MP_BAR", False)) if act_cls else False
    max_mp = _safe_int(getattr(act_cls, "MAX_MP", 0) if act_cls else 0)
    if not max_mp and up_row:
        max_mp = _safe_int(up_row.get("iMp"))
    resource_pool = getattr(act_cls, "RESOURCE_POOL", None) if act_cls else None
    abilities_map: Mapping[int, Any] = getattr(act_cls, "ABILITIES", {}) if act_cls else {}

    base_stats = {
        "levelRef": _safe_int((up_row or {}).get("nLevel"), 5),
        "hp": _safe_int((up_row or {}).get("iHp")),
        "attack": _safe_int((up_row or {}).get("iAttack")),
        "energyAttack": _safe_int((up_row or {}).get("iEgAtk")),
        "armor": _safe_int((up_row or {}).get("iArmor")),
        "energyArmor": _safe_int((up_row or {}).get("iEgArmor")),
        "speed": _safe_int((up_row or {}).get("iSpeed")),
        "fireIntervalMs": _safe_int((up_row or {}).get("iFireInterv")),
        "fireRange": _safe_int((up_row or {}).get("nFireRange")),
        "collisionRadius": 36,
        "hasMpBar": has_mp_bar,
        "maxMp": max_mp,
        "mpRecover": _safe_int(getattr(resource_pool, "regen_per_sec", None) or (up_row or {}).get("iMpRecover")),
    }

    # Build skill entries from authoritative base table + manifest skills + class abilities.
    slot_candidates: list[tuple[str, int | None, int]] = []
    if base_row:
        mapping = [
            ("basic", 0, _safe_int(base_row.get("nBullet"))),
            ("e", 1, _safe_int(base_row.get("nSkill1"))),
            ("space", 2, _safe_int(base_row.get("nSkill2"))),
            ("r", 10, _safe_int(base_row.get("nSkill3"))),
        ]
        # nSkill4/nSkill5 often hold passive/secondary IDs when > 0
        for col in ("nSkill4", "nSkill5"):
            sid = _safe_int(base_row.get(col))
            if sid > 0:
                mapping.append(("passive", None, sid))
        slot_candidates.extend(mapping)

    if tank_id == TANK_ID:
        slot_candidates = [("basic", 0, BASIC), ("passive", None, PASSIVE), ("e", 1, TELEPORT),
                           ("space", 2, BEAM), ("r", 10, EVOLUTION)]

    if tank_id == luffy_data.TANK_ID:
        slot_candidates = [("basic", 0, luffy_data.BASIC), ("passive", None, luffy_data.PASSIVE),
                           ("e", 1, luffy_data.DASH), ("space", 2, luffy_data.SPACE),
                           ("r", 10, luffy_data.EVOLUTION)]

    seen_skill_ids: set[int] = {sid for _, _, sid in slot_candidates if sid > 0}
    if organized_manifest and isinstance(organized_manifest.get("skills"), Mapping):
        for s_entry in organized_manifest["skills"].values():
            if not isinstance(s_entry, Mapping):
                continue
            sid = _safe_int(s_entry.get("skillId"))
            slot_name = str(s_entry.get("slot") or "extra").lower()
            if sid > 0 and sid not in seen_skill_ids:
                slot_num = {"basic": 0, "e": 1, "space": 2, "r": 10}.get(slot_name)
                slot_candidates.append((slot_name, slot_num, sid))
                seen_skill_ids.add(sid)

    icon_urls_by_skill = _skill_icons_from_manifest(organized_manifest, slug, origin, slot_candidates)

    if tank_id == TANK_ID and BEAM in icon_urls_by_skill:
        icon_urls_by_skill[EVOLUTION] = icon_urls_by_skill[BEAM]
        icon_urls_by_skill[BURST] = icon_urls_by_skill[BEAM]

    skills_out: list[dict[str, Any]] = []
    for slot_label, slot_num, sid in slot_candidates:
        if sid <= 0:
            continue
        srow = studio_skill_row(sid, custom_skills.get(sid) or _table_row_safe("SkillTemplate_table.xml", nId=sid) or {})
        srow = luffy_data.studio_skill_row(sid, srow)
        ab = abilities_map.get(slot_num) if slot_num is not None else None
        cpool = getattr(ab, "charge_pool", None) if ab is not None else None
        stype = _safe_int(srow.get("iSType"), 0)
        sk_name, sk_desc = _localize_skill(sid, srow)
        skills_out.append(
            {
                "skillId": sid,
                "slot": slot_label,
                "slotKey": slot_label,
                "name": sk_name,
                "description": sk_desc,
                "iconUrl": icon_urls_by_skill.get(sid),
                "cooldownMs": _safe_int(getattr(ab, "cooldown_ms", None) or srow.get("iCoolTime")),
                "castPrepMs": _safe_int(srow.get("iSingTime") or (getattr(ab, "params", {}) or {}).get("windup_ms")),
                "cost": _safe_int(getattr(ab, "cost", None) or srow.get("iConsumeValue")),
                "range": _safe_int(srow.get("iRange") or base_stats["fireRange"]),
                "flyRange": _safe_int(srow.get("iFlyRange")),
                "selectRange": _safe_int(srow.get("iSelectRange")),
                "rangeType": _safe_int(srow.get("iSRangeType")),
                "rangeParam": _safe_int(srow.get("iSRangeParam")),
                "targetType": stype,
                "targetTypeLabel": _SKILL_TARGET_LABELS.get(stype, f"Type {stype}"),
                "bulletEffectId": _safe_int(srow.get("iBulletEffectId")),
                "skillEffectId": _safe_int(srow.get("iSkillEffectId")),
                "maxCharges": _safe_int(getattr(cpool, "maximum", 0)) if cpool else (
                    _safe_int(srow.get("iStackCount")) if _safe_int(srow.get("iStackCount"), -1) > 1 else 0
                ),
                "rechargeMs": _safe_int(getattr(cpool, "recharge_ms", 0)) if cpool else 0,
            }
        )

    extras = {
        "borrowableE": bool(getattr(act_cls, "BORROWABLE_E", True)) if act_cls else True,
        "actionClass": act_cls.__name__ if act_cls else str((custom_manifest or {}).get("className") or ""),
    }
    return base_stats, skills_out, extras


def get_tank_detail(identifier: str, *, assets_root: Path | None = None) -> dict[str, Any] | None:
    """Lazy-load full semantic asset catalog, animation metadata, stats, and diagnostics for one tank."""
    base_assets = (assets_root or ASSETS_DIR).resolve()
    summary_doc = list_tanks(assets_root=base_assets)
    ident_str = str(identifier or "").strip().lower()
    target_row = next(
        (r for r in summary_doc["tanks"] if r["slug"].lower() == ident_str or str(r["tankId"]) == ident_str),
        None,
    )
    if target_row is None:
        return None

    tank_id = int(target_row["tankId"])
    slug = str(target_row["slug"])
    origin = str(target_row["origin"])

    assets_list: list[dict[str, Any]] = []
    unresolved_list: list[dict[str, Any]] = []
    appearances_info: dict[str, Any] = {
        "default": int(target_row["defaultExternalId"]),
        "options": [],
    }

    organized_manifest: dict[str, Any] | None = None
    custom_manifest: dict[str, Any] | None = None

    if origin == "legacy":
        organized_manifest = _load_json(base_assets / "tanks" / slug / "manifest.json")
        if organized_manifest:
            raw_app = organized_manifest.get("appearances") or {}
            default_ext = _safe_int(raw_app.get("default") or target_row["defaultExternalId"])
            app_options: list[dict[str, Any]] = []
            if default_ext:
                app_options.append({"externalId": default_ext, "kind": "default", "label": f"Default ({default_ext})"})
            for kind, key in (("skin", "skins"), ("level_look", "levelLooks"), ("transform", "transforms")):
                for eid in raw_app.get(key) or ():
                    eid_int = _safe_int(eid)
                    if eid_int > 0:
                        app_options.append({"externalId": eid_int, "kind": kind, "label": f"{kind.replace('_', ' ').title()} ({eid_int})"})
            appearances_info = {
                "default": default_ext,
                "skins": list(raw_app.get("skins") or ()),
                "levelLooks": list(raw_app.get("levelLooks") or ()),
                "transforms": list(raw_app.get("transforms") or ()),
                "options": app_options,
            }

            raw_assets = organized_manifest.get("assets") or {}
            for skey, entry in raw_assets.items():
                if not isinstance(entry, Mapping):
                    continue
                url = _organized_url_for_entry(entry)
                repo_path = str(entry.get("repoPath") or "")
                filename = Path(repo_path).name if repo_path else skey
                category = str(entry.get("category") or "other")
                meta = _load_meta_for_organized(entry, slug, base_assets)
                frame_count = len(meta.get("frames") or ()) if isinstance(meta, Mapping) else None
                if frame_count in (None, 0) and isinstance(meta, Mapping) and meta.get("directionLayout"):
                    dl = meta["directionLayout"]
                    frame_count = _safe_int(dl.get("groups"), 1) * _safe_int(dl.get("framesPerDirection"), 1)
                disk_ok = bool(url and resolve_organized_asset_path(url[len("/organized-assets/"):], assets_root=base_assets))
                assoc_app = ""
                rt = str(entry.get("runtimeTarget") or "")
                if rt.startswith("appearance:") or rt.startswith("ui_portrait:") or rt.startswith("ui_selection_head:"):
                    assoc_app = _parse_runtime_id(rt)
                assoc_skill = ""
                if rt.startswith("skill:") or rt.startswith("ui_skill:") or rt.startswith("skill_icon:"):
                    assoc_skill = _parse_runtime_id(rt)
                display_name = ""
                if rt.startswith("buff:"):
                    bid = _safe_int(_parse_runtime_id(rt))
                    brow = _table_row_safe("BuffTemplate_table.xml", nBuffId=bid) if bid > 0 else None
                    display_name, _ = _localize_buff(bid, brow)
                elif assoc_skill:
                    sid = _safe_int(assoc_skill)
                    srow = _table_row_safe("SkillTemplate_table.xml", nId=sid) if sid > 0 else None
                    display_name, _ = _localize_skill(sid, srow)

                assets_list.append(
                    {
                        "semanticKey": skey,
                        "group": _asset_group_for_entry(skey, category, filename),
                        "category": category,
                        "filename": filename,
                        "displayName": display_name,
                        "relativePath": repo_path,
                        "url": url,
                        "mediaKind": _media_kind(repo_path or filename),
                        "logical": str(entry.get("logical") or ""),
                        "runtimeTarget": rt,
                        "runtimeId": _parse_runtime_id(rt),
                        "associatedSkill": assoc_skill,
                        "associatedAppearance": assoc_app,
                        "width": entry.get("width"),
                        "height": entry.get("height"),
                        "bytes": entry.get("bytes"),
                        "frameCount": frame_count,
                        "animationMeta": meta,
                        "shared": bool(entry.get("shared")),
                        "sharedKey": entry.get("sharedKey"),
                        "sha256": str(entry.get("sha256") or ""),
                        "originalSha256": str(entry.get("originalSha256") or ""),
                        "artworkOverride": bool(entry.get("artworkOverride")),
                        "overrideEnabled": bool(entry.get("overrideEnabled")),
                        "sourceUrl": str(entry.get("sourceUrl") or ""),
                        "validationStatus": "ok" if disk_ok and entry.get("sha256") else "error",
                        "provenance": "shared_organized" if entry.get("shared") else "legacy_organized",
                    }
                )
            for unres in organized_manifest.get("unresolved") or ():
                if isinstance(unres, Mapping):
                    unresolved_list.append(dict(unres))
    else:
        pkg_dir, custom_manifest, asset_manifest = _custom_manifest_pair(slug)
        default_ext = _safe_int((custom_manifest or {}).get("defaultExternalId") or target_row["defaultExternalId"])
        appearances_info = {
            "default": default_ext,
            "skins": [],
            "levelLooks": [],
            "transforms": [],
            "options": [{"externalId": default_ext, "kind": "default", "label": f"Default ({default_ext})"}] if default_ext else [],
        }
        if pkg_dir and asset_manifest and isinstance(asset_manifest.get("assets"), Mapping):
            key_group = {
                "body": "body_cannon",
                "cannon": "body_cannon",
                "portrait": "portraits",
                "micro": "portraits",
                "skill_basic": "basic_attack",
                "skill_passive": "passive",
                "skill_e": "skills",
                "skill_r": "skills",
                "skill_space": "skills",
                "bullet": "projectiles",
                "explode": "buffs_effects",
                "fire": "audio",
                "hit": "audio",
            }
            for key, entry in sorted(asset_manifest["assets"].items()):
                if not isinstance(entry, Mapping):
                    continue
                rel = str(entry.get("path") or "")
                fname = Path(rel).name
                disk_path = resolve_custom_preview_asset(slug, fname)
                disk_sha = sha256_file(disk_path) if disk_path else ""
                w, h = entry.get("width"), entry.get("height")
                if disk_path and disk_path.suffix.lower() == ".png" and (w is None or h is None):
                    try:
                        w, h = read_png_dimensions(disk_path)
                    except Exception:
                        pass
                frame_count = None
                anim_meta = None
                if key == "body" and w and h:
                    cols = max(1, _safe_int(w) // 200)
                    frame_count = 8 * cols
                    anim_meta = {
                        "format": "png-sheet",
                        "grid": {"width": 200, "height": 200},
                        "directionLayout": {"mode": "eight-groups", "groups": 8, "framesPerDirection": cols},
                    }
                elif key == "cannon" and w:
                    cols = max(1, _safe_int(w) // 200)
                    frame_count = cols
                    anim_meta = {
                        "format": "png-sheet",
                        "grid": {"width": 200, "height": 200},
                        "directionLayout": {"mode": "rotate", "framesPerDirection": cols},
                    }
                elif key == "explode":
                    frame_count = 2
                elif key == "bullet":
                    frame_count = 1
                assets_list.append(
                    {
                        "semanticKey": key,
                        "group": key_group.get(key, "other"),
                        "category": "custom_package",
                        "filename": fname,
                        "relativePath": f"server/bangbang/gameplay/tanks/custom/{slug}/{rel}",
                        "url": f"/api/dev/tank-studio/custom-asset/{slug}/{fname}",
                        "mediaKind": _media_kind(fname),
                        "logical": str(entry.get("logical") or ""),
                        "runtimeTarget": f"custom:{tank_id}:{key}",
                        "runtimeId": str(tank_id),
                        "associatedSkill": key if key.startswith("skill_") else "",
                        "associatedAppearance": str(default_ext) if key in ("body", "cannon", "portrait") else "",
                        "width": w,
                        "height": h,
                        "bytes": entry.get("bytes"),
                        "frameCount": frame_count,
                        "animationMeta": anim_meta,
                        "shared": False,
                        "sharedKey": None,
                        "sha256": str(entry.get("sha256") or disk_sha),
                        "originalSha256": str(entry.get("sha256") or disk_sha),
                        "artworkOverride": False,
                        "overrideEnabled": False,
                        "sourceUrl": "",
                        "validationStatus": "ok" if (disk_path and disk_sha == entry.get("sha256")) else "error",
                        "provenance": "custom_m11_package",
                    }
                )

    base_stats, skills_out, extras = _inspect_skills_and_stats(
        tank_id,
        slug,
        origin=origin,
        custom_manifest=custom_manifest,
        organized_manifest=organized_manifest,
    )
    practice_supported = tank_id in tank_action_classes()
    practice_note = (
        ""
        if practice_supported
        else "Custom tank is currently disabled in REGISTRY; set BB_ENABLE_DEV_FIXTURES=1 or BB_ENABLE_CUSTOM_TANKS="
        + slug
        + " to run live practice."
    )

    return {
        "schemaVersion": 1,
        "tank": {
            **target_row,
            **extras,
            "practiceSupported": practice_supported,
            "practiceNote": practice_note,
        },
        "baseStats": base_stats,
        "appearances": appearances_info,
        "skills": skills_out,
        "assets": assets_list,
        "unresolved": unresolved_list,
        "diagnostics": {
            "totalAssets": len(assets_list),
            "validAssets": sum(1 for a in assets_list if a["validationStatus"] == "ok"),
            "errorAssets": sum(1 for a in assets_list if a["validationStatus"] != "ok"),
            "unresolvedCount": len(unresolved_list),
            "retiredInspectionOnly": bool(target_row["retired"]),
        },
    }


def _actor_transform_external(arena: BattleArena, actor: Any, base_external: int, now: int) -> int:
    active_ext = int(base_external)
    latest_seq = -1
    for (owner_id, tpl), (ident, end_ms) in list(arena.active_buffs.items()):
        if owner_id != actor.id or end_ms <= now:
            continue
        row = _table_row_safe("BuffTemplate_table.xml", nBuffId=tpl)
        if row and _safe_int(row.get("nEffectType")) == 55 and ident > latest_seq:
            val_a = _safe_int(row.get("fEffectValA"))
            if val_a > 0:
                active_ext = val_a
                latest_seq = ident
    return active_ext


def _unpack_1564(body: bytes) -> dict[str, Any]:
    off = 0

    def take_vec(fmt: str) -> list[tuple[Any, ...]]:
        nonlocal off
        if off + 2 > len(body):
            return []
        (count,) = struct.unpack_from("<H", body, off)
        off += 2
        size = struct.calcsize(fmt)
        out: list[tuple[Any, ...]] = []
        for _ in range(count):
            if off + size > len(body):
                break
            out.append(struct.unpack_from(fmt, body, off))
            off += size
        return out

    return {
        "moves": take_vec("<IhhhBB"),
        "fires": take_vec("<IIhhhhhI"),
        "skills": take_vec("<IIIhhhhBB"),
        "hp": take_vec("<Ii"),
        "unknown4": take_vec("<I"),
        "mp": take_vec("<Ii"),
        "blown": [v[0] for v in take_vec("<I")],
        "removed": [v[0] for v in take_vec("<I")],
        "expired": [v[0] for v in take_vec("<I")],
        "shields": take_vec("<Ii"),
    }


class _PracticeSession:
    def __init__(self, session_id: str, tank_id: int, external_id: int | None, spawn_enemy: bool, spawn_ally: bool) -> None:
        self.session_id = session_id
        self.tank_id = int(tank_id)
        self.requested_external_id = external_id
        self.last_access = time.monotonic()
        self.events: list[dict[str, Any]] = []
        self._event_seq = 0
        self.projectiles: dict[int, dict[str, Any]] = {}
        self._scene_item_cache: dict[int, dict[str, Any]] = {}
        self._last_facing_deg: dict[int, float] = {}
        self._next_dummy_oid = 10

        defn = REGISTRY.get(self.tank_id)
        default_ext = int(external_id or (defn.default_external_id if defn else 0) or 0)
        if default_ext <= 0:
            up_row = _table_row_safe("TankUpTemplate_table.xml", nTankId=self.tank_id, nLevel=5)
            default_ext = _safe_int((up_row or {}).get("nExternal"), 0)
        self.base_external_id = default_ext
        self.slug = defn.slug if defn else str(self.tank_id)

        geom = BattleMap(7)
        px, py = geom.spawn(1, 0)
        enemy_pos = (1470, 996)  # Verified open TEST_DESERT position ~249px N of spawn(1,0)
        ally_pos = (1320, 1116)
        start_ms = 10_000
        self.clock = VirtualClock(start_ms)

        bots: list[dict[str, Any]] = []
        panda_ext = 43
        bots.append(
            {
                "object_id": 2,
                "acct_id": 900_002,
                "char_uuid": "studio-dummy-enemy-2",
                "name": "Mục tiêu địch",
                "tank_id": 10000003,
                "tank_level": 5,
                "tank_ext": panda_ext,
                "tank_strength": 0,
                "side": "enemies",
                "camp": 2,
                "ready": 1,
                "in_room": True,
                "test_spawn": enemy_pos,
            }
        )
        if spawn_ally:
            bots.append(
                {
                    "object_id": 3,
                    "acct_id": 900_003,
                    "char_uuid": "studio-dummy-ally-3",
                    "name": "Mục tiêu đồng minh",
                    "tank_id": 10000031,
                    "tank_level": 5,
                    "tank_ext": 193,
                    "tank_strength": 0,
                    "side": "allies",
                    "camp": 1,
                    "ready": 1,
                    "in_room": True,
                    "test_spawn": ally_pos,
                }
            )

        state: dict[str, Any] = {
            "char_id": 900_001,
            "name": str(defn.name if defn else self.tank_id),
            "tank_id": self.tank_id,
            "tank_level": 5,
            "tank_strength": 0,
            "tank_ext": self.base_external_id,
            "multiplayer_left": False,
            "room": {
                "room_id": 99_701,
                "map_id": 7,
                "mode": 2,
                "room_type": 2,
                "camp": 1,
                "name": "TankStudioPractice",
                "max_num": 10,
                "min_num": 2,
                "ob_num": 0,
                "state": 1,
                "tank_test": True,
                "ruleset": "pvp_competitive",
            },
            "battle": {
                "scene_id": 99_701,
                "map_id": 7,
                "mode": 2,
                "room_type": 2,
                "entered": True,
                "loaded": 100,
                "entered_at": start_ms,
                "ruleset": "pvp_competitive",
            },
            "bots": bots,
        }

        self.arena = BattleArena(
            state,
            clock=self.clock,
            rng=random.Random(1),
            bot_attacks=False,
        )
        # Ensure spawned player is at walkable Map 7 spawn(1,0) and unlock intro gate immediately.
        if self.arena.pk and self.arena.pk.get("intro_until", 0) > self.clock.now:
            self.clock.set(int(self.arena.pk["intro_until"]) + 20)

        self._map_bounds = {
            "width": int(self.arena.geometry.width),
            "height": int(self.arena.geometry.height),
            "obstacles": [list(w) for w in self.arena.geometry.walls],
        }
        origin = defn.origin if defn else "legacy"
        self._base_row: dict[str, Any] = {}
        self._custom_skills: dict[int, Mapping[str, Any]] = {}
        org_manifest = None
        if origin == "legacy":
            self._base_row = _table_row_safe("TankBaseTemplate_table.xml", nTankId=self.tank_id) or {}
            org_manifest = _load_json(ASSETS_DIR / "tanks" / self.slug / "manifest.json")
        else:
            _, c_man, _ = _custom_manifest_pair(self.slug)
            if c_man and isinstance(c_man.get("templates"), Mapping):
                tpls = c_man["templates"]
                base_list = tpls.get("TankBaseTemplate_table.xml") or []
                if base_list:
                    self._base_row = dict(base_list[0])
                for srow in tpls.get("SkillTemplate_table.xml") or []:
                    if "nId" in srow:
                        self._custom_skills[_safe_int(srow["nId"])] = srow
        slot_cands: list[tuple[str, int | None, int]] = []
        if self._base_row:
            slot_cands = [
                ("basic", 0, _safe_int(self._base_row.get("nBullet"))),
                ("e", 1, _safe_int(self._base_row.get("nSkill1"))),
                ("space", 2, _safe_int(self._base_row.get("nSkill2"))),
                ("r", 10, _safe_int(self._base_row.get("nSkill3"))),
            ]
        self._skill_icon_map = _skill_icons_from_manifest(org_manifest, self.slug, origin, slot_cands)
        for sid, row in self._custom_skills.items():
            icon = row.get("customIcon")
            if icon and icon in c_man.get("assets", {}):
                filename = Path(c_man["assets"][icon]).name
                self._skill_icon_map[sid] = f"/api/dev/tank-studio/custom-asset/{self.slug}/{filename}"
        if self.tank_id == TANK_ID and BEAM in self._skill_icon_map:
            self._skill_icon_map.setdefault(EVOLUTION, self._skill_icon_map[BEAM])
            self._skill_icon_map.setdefault(BURST, self._skill_icon_map[BEAM])

        init_packets = self.arena.tick(self.clock.now)
        if not spawn_enemy:
            # Keep arena.bot valid only if caller asked for 0 enemies? Leave enemyAlive=False cleanly if desired,
            # though default always keeps 1 enemy dummy.
            pass
        self._record_packets(init_packets, {})

    def _push_event(self, kind: str, detail: dict[str, Any]) -> None:
        self._event_seq += 1
        self.events.append({"seq": self._event_seq, "timeMs": self.clock.now, "kind": kind, **detail})
        if len(self.events) > 60:
            self.events = self.events[-60:]

    def _actor_external(self, actor_id: int) -> int:
        actor = self.arena.actors.get(int(actor_id))
        if actor is None:
            return self.base_external_id
        base = self.base_external_id if actor is self.arena.player else int(actor.info.get("tank_ext") or 0)
        if base <= 0:
            return 0
        return _actor_transform_external(self.arena, actor, base, self.clock.now)

    def _sync_scene_items_cache(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        live_ids: set[int] = set()
        raw_objs = getattr(self.arena, "objects", None) or {}
        pkt_len = struct.calcsize("<IIhhiBiIiH")
        for ident, hex_body in sorted(raw_objs.items()):
            try:
                raw = bytes.fromhex(str(hex_body))
            except ValueError:
                continue
            if len(raw) < pkt_len:
                continue
            oid, tpl, x, y, hp, camp, _unk0, owner_id, _unk1, _unk2 = struct.unpack_from("<IIhhiBiIiH", raw)
            entry = {
                "objectId": int(oid),
                "templateId": int(tpl),
                "x": int(x),
                "y": int(y),
                "hp": int(hp),
                "camp": int(camp),
                "ownerId": int(owner_id),
            }
            live_ids.add(int(oid))
            self._scene_item_cache[int(oid)] = entry
            items.append(entry)
        return items

    def _record_packets(self, packets: list[tuple[int, bytes]], prev_hps: Mapping[int, float]) -> None:
        now = self.clock.now
        for actor in self.arena.actors.values():
            ax, ay = actor.position_at(now)
            if actor.id in prev_hps:
                delta = float(actor.hp) - prev_hps[actor.id]
                if delta <= -0.5:
                    self._push_event(
                        "damage",
                        {
                            "targetId": actor.id,
                            "targetName": str(actor.info.get("name") or actor.id),
                            "amount": round(-delta, 1),
                            "pos": [round(ax), round(ay)],
                        },
                    )
                elif delta >= 0.5:
                    self._push_event(
                        "heal",
                        {
                            "targetId": actor.id,
                            "targetName": str(actor.info.get("name") or actor.id),
                            "amount": round(delta, 1),
                            "pos": [round(ax), round(ay)],
                        },
                    )

        for mid, body in packets:
            if mid == 1564:
                vec = _unpack_1564(body)
                for ident, owner, sx, sy, dx, dy, speed, template in vec["fires"]:
                    dist = ((dx - sx) ** 2 + (dy - sy) ** 2) ** 0.5
                    dur = max(1, round(dist * 1000 / max(1, speed)))
                    caster_ext = self._actor_external(owner)
                    self.projectiles[ident] = {
                        "id": ident,
                        "ownerId": owner,
                        "casterExternalId": caster_ext,
                        "templateId": template,
                        "start": [sx, sy],
                        "end": [dx, dy],
                        "speed": speed,
                        "beginMs": now,
                        "finishMs": now + dur,
                    }
                    self._push_event(
                        "fire",
                        {
                            "id": ident,
                            "ownerId": owner,
                            "casterExternalId": caster_ext,
                            "templateId": template,
                            "start": [sx, sy],
                            "dest": [dx, dy],
                        },
                    )
                for owner, target, skill_id, sx, sy, dx, dy, ready, _ in vec["skills"]:
                    actor = self.arena.actors.get(owner)
                    form = {"songokuStage": actor.info.get("songoku_stage", 0)} if skill_id in (BEAM, BURST, EVOLUTION) and actor else {}
                    if actor and actor.info['tank_id'] == luffy_data.TANK_ID:
                        form = {"luffyGear": actor.gear, "luffyHaki": actor.haki_gear if actor.haki_active(now) else None}
                    self._push_event(
                        "skill",
                        {
                            "ownerId": owner,
                            "targetId": target,
                            "skillId": skill_id,
                            **form,
                            "ready": bool(ready),
                            "start": [sx, sy],
                            "dest": [dx, dy],
                        },
                    )
                for bid in vec["blown"]:
                    if bid in self.projectiles:
                        p = self.projectiles.pop(bid)
                        self._push_event(
                            "impact",
                            {
                                "id": bid,
                                "ownerId": p["ownerId"],
                                "casterExternalId": p["casterExternalId"],
                                "templateId": p["templateId"],
                                "start": p["start"],
                                "pos": [round(p["end"][0]), round(p["end"][1])],
                            },
                        )
                for eid in vec["expired"]:
                    if eid in self.projectiles:
                        self.projectiles.pop(eid, None)
                    elif eid in self._scene_item_cache:
                        item = self._scene_item_cache.pop(eid)
                        self._push_event(
                            "object_removed",
                            {
                                "objectId": eid,
                                "templateId": item["templateId"],
                                "pos": [item["x"], item["y"]],
                                "reason": "expired",
                            },
                        )
                for rid in vec["removed"]:
                    if rid in self.projectiles:
                        self.projectiles.pop(rid, None)
                    elif rid in self._scene_item_cache:
                        item = self._scene_item_cache.pop(rid)
                        self._push_event(
                            "object_removed",
                            {
                                "objectId": rid,
                                "templateId": item["templateId"],
                                "pos": [item["x"], item["y"]],
                                "reason": "removed",
                            },
                        )
            elif mid == 1562 and len(body) >= 12:
                bid, sx, sy, dx, dy = struct.unpack_from("<Ihhhh", body)
                if bid in self.projectiles:
                    p = self.projectiles[bid]
                    p["start"] = [sx, sy]
                    p["end"] = [dx, dy]
                    p["beginMs"] = now
                    dist = ((dx - sx) ** 2 + (dy - sy) ** 2) ** 0.5
                    p["finishMs"] = now + max(1, round(dist * 1000 / max(1, p["speed"])))
            elif mid == 1558 and len(body) >= 21:
                target_id, tpl, ident, stacks, owner_id, dur = struct.unpack_from("<IIIBII", body)
                t_actor = self.arena.actors.get(target_id)
                t_pos = None
                if t_actor is not None:
                    tx, ty = t_actor.position_at(now)
                    t_pos = [round(tx), round(ty)]
                self._push_event(
                    "buff_add",
                    {
                        "targetId": target_id,
                        "ownerId": owner_id,
                        "templateId": tpl,
                        "stacks": stacks,
                        "durationMs": dur,
                        "pos": t_pos,
                    },
                )
            elif mid == 1559 and len(body) >= 8:
                actor_id, ident = struct.unpack_from("<II", body)
                self._push_event("buff_remove", {"targetId": actor_id, "instanceId": ident})
            elif mid == 1583 and len(body) >= 8:
                actor_id, skill_id = struct.unpack_from("<II", body)
                self._push_event("cast_interrupted", {"actorId": actor_id, "skillId": skill_id})

        self._sync_scene_items_cache()
        for bid in [k for k, p in self.projectiles.items() if p["finishMs"] < now - 40]:
            self.projectiles.pop(bid, None)

    def snapshot_hps(self) -> dict[int, float]:
        return {aid: float(actor.hp) for aid, actor in self.arena.actors.items()}

    def _slot_snapshot(self, slot: int) -> dict[str, Any]:
        player = self.arena.player
        now = self.clock.now
        sid = player.slot_skill_id(slot)
        blocked_slot = player.skill_sealed(slot, now)
        end_ms = int(player.cooldowns.get(slot, 0))
        next_charge_in = 0
        is_luffy = player.info['tank_id'] == luffy_data.TANK_ID
        if is_luffy:
            _, payload = player._cooldown(slot, now=now)
            sid, _, count, end_ms, next_charge = struct.unpack_from('<IBbQQ', payload)
            blocked_slot = blocked_slot or count == 0
            next_charge_in = max(0, next_charge - now)
        elif player.info['tank_id'] == TANK_ID and slot == 10:
            _, payload = player._cooldown(slot, now=now)
            sid, _, count, end_ms, _ = struct.unpack_from('<IBbQQ', payload)
        if sid <= 0:
            col = {0: "nBullet", 1: "nSkill1", 2: "nSkill2", 10: "nSkill3"}.get(slot)
            if col:
                sid = _safe_int(self._base_row.get(col), 0)
        srow = self._custom_skills.get(sid) or _table_row_safe("SkillTemplate_table.xml", nId=sid) or {}
        srow = studio_skill_row(sid, srow, player.info.get("songoku_stage", 0))
        if is_luffy:
            srow = luffy_data.studio_skill_row(sid, srow, player.gear)
        ready_in = max(0, end_ms - now)
        ab_map = getattr(player, "ABILITIES", None)
        ab = ab_map.get(slot) if isinstance(ab_map, Mapping) else None
        charges = None
        max_charges = 0
        if ab is not None and getattr(ab, "charge_pool", None) is not None:
            st = player.ability_state.get(slot, {})
            ab.charge_pool.sync(player, st, now)
            charges = int(st.get("available", ab.charge_pool.maximum))
            max_charges = int(ab.charge_pool.maximum)
            next_at = int(st.get("next_charge_at", 0))
            next_charge_in = max(0, next_at - now) if next_at > now else 0
        slot_name = {0: "basic", 1: "e", 2: "space", 10: "r"}.get(slot, str(slot))
        sk_name, sk_desc = _localize_skill(sid, srow)
        return {
            "slot": slot,
            "slotKey": slot_name,
            "skillId": sid,
            "name": sk_name,
            "description": sk_desc,
            "iconUrl": self._skill_icon_map.get(sid),
            "readyInMs": ready_in,
            "cooldownMs": _safe_int(srow.get("iCoolTime") or (getattr(ab, "cooldown_ms", 0) if ab else 0)),
            "charges": charges,
            "maxCharges": max_charges,
            "nextChargeInMs": next_charge_in,
            "sealed": bool(blocked_slot),
            "range": _safe_int(srow.get("iRange") or player.stats.get("nFireRange")),
            "selectRange": _safe_int(srow.get("iSelectRange")),
            "rangeType": _safe_int(srow.get("iSRangeType")),
            "rangeParam": _safe_int(srow.get("iSRangeParam")),
            "targetType": _safe_int(srow.get("iSType")),
        }

    def to_snapshot(self) -> dict[str, Any]:
        now = self.clock.now
        player = self.arena.player
        px, py = player.position_at(now)
        player_active_ext = _actor_transform_external(self.arena, player, self.base_external_id, now)
        defn = REGISTRY.get(self.tank_id)

        def actor_buffs(actor: Any) -> list[dict[str, Any]]:
            out = []
            sources = getattr(actor, "buff_sources", {}) or {}
            started = getattr(actor, "buff_started", {}) or {}
            for (owner_id, tpl), (ident, end_ms) in sorted(self.arena.active_buffs.items()):
                if owner_id != actor.id or end_ms <= now:
                    continue
                brow = _table_row_safe("BuffTemplate_table.xml", nBuffId=tpl) or {}
                b_name, b_desc = _localize_buff(tpl, brow)
                rem_ms = int(end_ms - now)
                is_perm = bool(rem_ms >= 86_400_000 or _safe_int(brow.get("iPersistTime"), 0) < 0)
                hud_vis = bool(
                    _safe_int(brow.get("isShow"), 0) == 1
                    or (bool(brow.get("szBuffIcon")) and bool(b_name or b_desc))
                )
                out.append(
                    {
                        "templateId": int(tpl),
                        "instanceId": int(ident),
                        "casterId": int(sources.get(tpl, owner_id)),
                        "startedAt": int(started.get(tpl, now)),
                        "remainingMs": rem_ms,
                        "permanent": is_perm,
                        "hudVisible": hud_vis,
                        "stacks": int(self.arena.actor_buff_stacks(actor, tpl) if hasattr(self.arena, "actor_buff_stacks") else actor.buff_stacks.get(tpl, 1)),
                        "name": b_name,
                        "desc": b_desc or b_name,
                    }
                )
            return out

        def actor_shield(actor: Any) -> int:
            total = 0
            for sh in getattr(actor, "shields", ()) or ():
                if getattr(sh, "expires_at", now + 1) > now:
                    total += int(round(float(getattr(sh, "remaining", 0))))
            return total

        actors_out: list[dict[str, Any]] = []
        for aid, actor in sorted(self.arena.actors.items()):
            ax, ay = actor.position_at(now)
            ext = player_active_ext if actor is player else int(actor.info.get("tank_ext") or 0)
            if actor is not player and ext > 0:
                ext = _actor_transform_external(self.arena, actor, ext, now)
            motion = getattr(actor, "motion", None)
            moving = bool(motion is not None and len(motion) >= 4 and motion[3] > now)
            if motion is not None and len(motion) >= 2:
                mdx = float(motion[1][0]) - float(motion[0][0])
                mdy = float(motion[1][1]) - float(motion[0][1])
                if abs(mdx) > 1e-3 or abs(mdy) > 1e-3:
                    self._last_facing_deg[int(aid)] = round(math.degrees(math.atan2(mdx, -mdy)) % 360.0, 1)
            facing_deg = self._last_facing_deg.get(int(aid), 0.0 if actor is player else 180.0)
            actors_out.append(
                {
                    "objectId": int(aid),
                    "isSelf": actor is player,
                    "isDummy": bool(actor is not player and not actor.info.get("npc_template")),
                    "isSummon": bool(actor.info.get("npc_template")),
                    "tankId": int(actor.info.get("tank_id") or 0),
                    "externalId": ext,
                    "camp": int(actor.camp),
                    "name": str(actor.info.get("name") or f"Actor {aid}"),
                    "x": round(ax, 1),
                    "y": round(ay, 1),
                    "moving": moving,
                    "facingDeg": facing_deg,
                    "hp": round(float(actor.hp), 1),
                    "maxHp": round(float(actor.max_hp), 1),
                    "shield": actor_shield(actor),
                    "alive": bool(actor.alive),
                    "collisionRadius": 36,
                    "buffs": actor_buffs(actor),
                }
            )

        proj_out: list[dict[str, Any]] = []
        for p in self.projectiles.values():
            dur = max(1, p["finishMs"] - p["beginMs"])
            frac = max(0.0, min(1.0, (now - p["beginMs"]) / dur))
            cx = p["start"][0] + (p["end"][0] - p["start"][0]) * frac
            cy = p["start"][1] + (p["end"][1] - p["start"][1]) * frac
            proj_out.append(
                {
                    **p,
                    "x": round(cx, 1),
                    "y": round(cy, 1),
                }
            )

        scene_items_out = self._sync_scene_items_cache()
        ready_state = getattr(player, "ready", None)
        slots_order = sorted(player.cooldowns.keys(), key=lambda s: (0 if s == 0 else 1 if s == 1 else 2 if s == 2 else 3, s))
        return {
            "sessionId": self.session_id,
            "timeMs": int(now),
            "mapId": 7,
            "mapBounds": self._map_bounds,
            "player": {
                "objectId": int(player.id),
                "tankId": self.tank_id,
                "slug": self.slug,
                "name": str(defn.name if defn else self.slug),
                "externalId": self.base_external_id,
                "activeExternalId": player_active_ext,
                "x": round(px, 1),
                "y": round(py, 1),
                "hp": round(float(player.hp), 1),
                "maxHp": round(float(player.max_hp), 1),
                "shield": actor_shield(player),
                "hasMpBar": bool(getattr(player, "HAS_MP_BAR", False)),
                "mp": int(getattr(player, "mp", 0)),
                "maxMp": int(getattr(player, "MAX_MP", 0) or player.stats.get("iMp", 0)),
                "speed": int(player._speed(now)),
                "alive": bool(player.alive),
                "collisionRadius": 36,
                "castPrep": {
                    "skillId": int(ready_state.get("skill") or 0),
                    "remainingMs": max(0, int(ready_state.get("windup_until", 0) - now)),
                }
                if isinstance(ready_state, dict)
                else None,
                "buffs": actor_buffs(player),
                "slots": [self._slot_snapshot(s) for s in slots_order],
            },
            "actors": actors_out,
            "projectiles": proj_out,
            "sceneItems": scene_items_out,
            "events": list(self.events[-20:]),
        }


class TankStudioPracticeManager:
    """Thread-safe in-memory manager for isolated developer practice sessions."""

    MAX_SESSIONS = 4
    TTL_SECONDS = 300.0

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, _PracticeSession] = {}

    def _prune_locked(self) -> None:
        now = time.monotonic()
        expired = [sid for sid, sess in self._sessions.items() if now - sess.last_access > self.TTL_SECONDS]
        for sid in expired:
            del self._sessions[sid]
        while len(self._sessions) >= self.MAX_SESSIONS:
            oldest = min(self._sessions, key=lambda k: self._sessions[k].last_access)
            del self._sessions[oldest]

    def create_session(
        self,
        tank_id: int,
        *,
        external_id: int | None = None,
        spawn_enemy: bool = True,
        spawn_ally: bool = False,
    ) -> dict[str, Any]:
        classes = tank_action_classes()
        tid = int(tank_id)
        if tid not in classes:
            raise ValueError(
                f"Tank {tid} is not currently loaded in REGISTRY; enable dev fixtures or custom tanks first."
            )
        with self._lock:
            self._prune_locked()
            sid = uuid.uuid4().hex[:16]
            sess = _PracticeSession(sid, tid, external_id, spawn_enemy=bool(spawn_enemy), spawn_ally=bool(spawn_ally))
            self._sessions[sid] = sess
            return sess.to_snapshot()

    def close_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            removed = self._sessions.pop(str(session_id or ""), None) is not None
            return {"closed": removed}

    def step_or_action(self, body: Mapping[str, Any]) -> dict[str, Any]:
        sid = str(body.get("sessionId") or "")
        action = str(body.get("action") or "step").strip().lower()
        with self._lock:
            self._prune_locked()
            sess = self._sessions.get(sid)
            if sess is None:
                raise KeyError(f"Unknown or expired practice session: {sid}")
            sess.last_access = time.monotonic()

            if action == "reset":
                new_sess = _PracticeSession(
                    sid,
                    sess.tank_id,
                    sess.requested_external_id,
                    spawn_enemy=True,
                    spawn_ally=any(a.camp == 1 and a is not sess.arena.player and not a.info.get("npc_template") for a in sess.arena.actors.values()),
                )
                self._sessions[sid] = new_sess
                return new_sess.to_snapshot()

            arena = sess.arena
            player = arena.player
            now = sess.clock.now
            prev_hps = sess.snapshot_hps()
            packets: list[tuple[int, bytes]] = []

            aim = body.get("gatlingAim")
            if (action in ("step", "move") and player.info['tank_id'] == luffy_data.TANK_ID
                    and player.channel and isinstance(aim, Mapping)):
                aim_x, aim_y = aim.get("x"), aim.get("y")
                if all(type(value) is int and 0 <= value <= 32767 for value in (aim_x, aim_y)):
                    packets.extend(player.handle(514, struct.pack('<Ihh', arena.scene_id, aim_x, aim_y)))

            if action == "move":
                direction = max(0, min(8, _safe_int(body.get("direction"), 8)))
                px, py = player.position_at(now)
                payload = struct.pack("<HHBI", max(0, round(px)), max(0, round(py)), direction, arena.scene_id)
                packets.extend(player.handle(501, payload))
            elif action == "basic":
                aim_x = _safe_int(body.get("x"), round(player.position_at(now)[0] + 200))
                aim_y = _safe_int(body.get("y"), round(player.position_at(now)[1]))
                px, py = player.position_at(now)
                payload = struct.pack("<Ihhhh", arena.scene_id, round(px), round(py), aim_x, aim_y)
                packets.extend(player.handle(510, payload))
            elif action == "cast":
                slot = _safe_int(body.get("slot"), 1)
                aim_x = _safe_int(body.get("x"), round(player.position_at(now)[0] + 150))
                aim_y = _safe_int(body.get("y"), round(player.position_at(now)[1]))
                target_id = _safe_int(body.get("targetId"), 0)
                if target_id == 0:
                    # Prefer explicit nearest enemy if slot 1/targeting skill needs an actor when not specified.
                    enemies = [a for a in arena.actors.values() if a.camp != player.camp and a.alive and not a.info.get("npc_template")]
                    if enemies:
                        px, py = player.position_at(now)
                        nearest = min(enemies, key=lambda a: (a.position_at(now)[0] - aim_x) ** 2 + (a.position_at(now)[1] - aim_y) ** 2)
                        nx, ny = nearest.position_at(now)
                        if ((nx - aim_x) ** 2 + (ny - aim_y) ** 2) <= 96 ** 2 or (slot == 1 and int(player.info.get("tank_id") or 0) != 10000042):
                            target_id = int(nearest.id)
                payload = struct.pack("<IIBhh", arena.scene_id, target_id, slot, aim_x, aim_y)
                packets.extend(player.handle(503, payload))
            elif action == "release_cast" and player.info['tank_id'] == luffy_data.TANK_ID:
                packets.extend(player.handle(514, struct.pack('<Ihh', arena.scene_id, -1, -1)))
            elif action == "spawn_target":
                camp = 1 if str(body.get("camp") or "enemy").lower() in ("1", "ally", "allies") else 2
                dummies = [a for a in arena.actors.values() if a is not player and not a.info.get("npc_template")]
                if len(dummies) < 6:
                    px, py = player.position_at(now)
                    req_x = _safe_int(body.get("x"), round(px + (160 if camp == 2 else -140)))
                    req_y = _safe_int(body.get("y"), round(py - 80))
                    clamped = arena.geometry.clamp_tank_position((req_x, req_y))
                    occupied = [a.position_at(now) for a in arena.actors.values() if a.alive]
                    pos = arena.free_position(clamped, now, occupied=occupied) or clamped
                    oid = max([10, *arena.actors.keys()]) + 1
                    dummy_tid = 10000031 if camp == 1 else 10000003
                    dummy_ext = 193 if camp == 1 else 43
                    cls = tank_action_classes()[dummy_tid]
                    info = normalize_actor_info(
                        {
                            "acct_id": 900_000 + oid,
                            "name": f"Mục tiêu {'đồng minh' if camp == 1 else 'địch'} #{oid}",
                            "tank_id": dummy_tid,
                            "tank_level": 5,
                            "tank_ext": dummy_ext,
                            "tank_strength": 0,
                            "side": "allies" if camp == 1 else "enemies",
                            "camp": camp,
                            "ready": 1,
                            "in_room": True,
                            "object_id": oid,
                            "test_spawn": pos,
                        },
                        arena.ruleset,
                        copy=True,
                    )
                    dummy = cls(arena, oid, info, camp, pos)
                    arena.apply_custom_base_stats(dummy)
                    arena.actors[oid] = dummy
                    if arena.pk and isinstance(arena.pk.get("stats"), dict):
                        arena.pk["stats"][oid] = [0] * 21
                    packets.extend(dummy.on_spawn(now) or [])
                    sess._push_event("spawn_dummy", {"actorId": oid, "camp": camp, "pos": [round(pos[0]), round(pos[1])]})
            elif action == "clear_targets":
                for aid in list(arena.actors.keys()):
                    actor = arena.actors[aid]
                    if actor is not player and actor is not arena.bot and not actor.info.get("npc_template"):
                        arena.actors.pop(aid, None)
                if arena.bot is not None and not arena.bot.alive:
                    arena.bot.hp = arena.bot.max_hp
                    arena.bot.generation += 1
                    sess._push_event("respawn_dummy", {"actorId": int(arena.bot.id)})
            elif action != "step":
                raise ValueError(f"Unsupported practice action: {action}")

            dt_ms = _safe_int(body.get("dtMs"), 20 if action == "step" else 0)
            if dt_ms > 0:
                dt_ms = max(16, min(200, dt_ms))
                elapsed = 0
                while elapsed < dt_ms:
                    step = min(20, dt_ms - elapsed)
                    t_now = sess.clock.advance(step)
                    packets.extend(arena.tick(t_now))
                    elapsed += step

            sess._record_packets(packets, prev_hps)
            return sess.to_snapshot()


PRACTICE_MANAGER = TankStudioPracticeManager()
