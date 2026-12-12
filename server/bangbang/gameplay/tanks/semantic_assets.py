"""Runtime semantic asset resolver and scoped override validator (M11.5).

Serves and validates opt-in overrides pointing into ``assets/tanks/<slug>/``
and ``assets/shared/`` strictly post-chain after baseline SHA-256 catalogs
verify. Never mutates ``data/bangbang.sqlite3`` or baseline catalogs, never
imports offline ``tools/``, and rejects cross-tank or unverified overrides.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import posixpath
from typing import Any, Mapping

from bangbang.application.paths import ASSETS_DIR
from bangbang.gameplay.tanks.custom_assets import read_png_dimensions, sha256_file
from bangbang.gameplay.tanks.registry import REGISTRY
from bangbang.gameplay.tanks.songoku_data import kit_payload
from bangbang.gameplay.tanks.luffy_data import kit_payload as luffy_kit
from bangbang.gameplay.tanks.luffy_visuals import build_luffy_visuals
from bangbang.gameplay.tanks.songoku_visuals import build_songoku_visuals

ALLOWED_ORGANIZED_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".wav", ".ogg", ".mp3", ".json"})
MEDIA_SERVE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".wav", ".ogg", ".mp3"})


def _load_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def resolve_organized_asset_path(
    rel_path: str,
    *,
    assets_root: Path | None = None,
) -> Path | None:
    """Resolve ``/organized-assets/<rel>`` strictly inside ``assets/tanks`` or ``assets/shared``."""
    base_assets = (assets_root or ASSETS_DIR).resolve()
    cleaned = posixpath.normpath("/" + str(rel_path or "").lstrip("/")).lstrip("/")
    if not cleaned or cleaned in (".", "..") or "\\" in cleaned:
        return None
    parts = [p for p in cleaned.split("/") if p]
    if len(parts) < 2 or parts[0] not in ("tanks", "shared") or any(p in (".", "..") for p in parts):
        return None
    if cleaned.lower().endswith(".swf") or "ruffle" in cleaned.lower():
        return None
    allowed_dir = (base_assets / parts[0]).resolve()
    target = (base_assets / cleaned).resolve()
    if not target.is_relative_to(allowed_dir) or not target.is_file() or target.is_symlink():
        return None
    if target.suffix.lower() not in ALLOWED_ORGANIZED_EXTS:
        return None
    return target


def _url_for_repo_path(repo_path: str) -> str | None:
    norm = str(repo_path or "").replace("\\", "/").lstrip("/")
    if norm.startswith("assets/tanks/"):
        return "/organized-assets/" + norm[len("assets/"):]
    if norm.startswith("assets/shared/"):
        return "/organized-assets/" + norm[len("assets/"):]
    return None


def _validate_and_build_record(
    *,
    tank_id: int,
    slug: str,
    skey: str,
    entry: Mapping[str, Any],
    base_assets: Path,
    require_artwork_flag: bool,
    artwork_override_allowed: bool,
) -> tuple[dict[str, Any] | None, str | None]:
    repo_path = str(entry.get("repoPath") or "")
    rel_url = _url_for_repo_path(repo_path)
    if not rel_url:
        return None, "invalid_repo_path"
    if rel_url.lower().endswith(".swf") or "ruffle" in rel_url.lower():
        return None, "forbidden_swf_or_ruffle"

    disk_path = resolve_organized_asset_path(rel_url[len("/organized-assets/"):], assets_root=base_assets)
    if disk_path is None or disk_path.suffix.lower() not in MEDIA_SERVE_EXTS:
        return None, f"missing_or_invalid_file:{repo_path}"

    expected_sha = str(entry.get("sha256") or "")
    original_sha = str(entry.get("originalSha256") or expected_sha)
    actual_sha = sha256_file(disk_path)
    if not expected_sha or actual_sha != expected_sha:
        return None, f"sha256_mismatch:manifest={expected_sha[:12]}_disk={actual_sha[:12]}"

    is_modified_art = bool(original_sha and actual_sha != original_sha)
    if is_modified_art and require_artwork_flag and not artwork_override_allowed:
        return None, "artwork_changed_without_artworkOverride_opt_in"

    width = entry.get("width")
    height = entry.get("height")
    if disk_path.suffix.lower() == ".png":
        try:
            pw, ph = read_png_dimensions(disk_path)
        except Exception as exc:
            return None, f"invalid_png:{exc}"
        if width is not None and height is not None and (pw != int(width) or ph != int(height)):
            return None, f"dimension_mismatch:expected={width}x{height}_actual={pw}x{ph}"
        width, height = pw, ph

    src_url = str(entry.get("sourceUrl") or "")
    logical = str(entry.get("logical") or "")
    rec: dict[str, Any] = {
        "url": rel_url,
        "sha256": actual_sha,
        "expectedLegacySha256": original_sha or actual_sha,
        "bytes": int(disk_path.stat().st_size),
        "logical": logical,
        "semanticKey": skey,
        "tankSlug": slug,
        "tankId": int(tank_id),
        "shared": bool(entry.get("shared")),
    }
    if src_url:
        rec["sourceUrl"] = src_url
    if width is not None and height is not None:
        rec["width"] = int(width)
        rec["height"] = int(height)

    meta_rel = entry.get("metaPath")
    if meta_rel:
        tank_dir = (base_assets / "tanks" / slug).resolve()
        meta_disk = (tank_dir / str(meta_rel)).resolve()
        tanks_or_shared = (base_assets / ("shared" if str(meta_rel).startswith("..") else f"tanks/{slug}")).resolve()
        if not meta_disk.is_relative_to(base_assets) or not meta_disk.is_file():
            return None, f"missing_metadata:{meta_rel}"
    return rec, None


def build_organized_overrides_payload(
    *,
    assets_root: Path | None = None,
    mode: str | None = None,
    tanks_filter: str | None = None,
) -> dict[str, Any]:
    """Compile scoped, hash-verified post-chain asset overrides from ``assets/tanks/``."""
    base_assets = (assets_root or ASSETS_DIR).resolve()
    tanks_dir = base_assets / "tanks"
    overrides_cfg = _load_json_safe(tanks_dir / "overrides.json") or {}

    eff_mode = (mode or os.environ.get("BB_ORGANIZED_ASSETS_MODE") or overrides_cfg.get("mode") or "overrides").strip().lower()
    if eff_mode not in ("off", "overrides", "all"):
        eff_mode = "overrides"

    if eff_mode == "off" or not (tanks_dir / "index.json").is_file():
        return {
            "schemaVersion": 1,
            "mode": eff_mode,
            "enabledTanks": [],
            "bySourceUrl": {},
            "byLogical": {},
            "songokuCombat": kit_payload(),
            "luffyCombat": luffy_kit(),
            "diagnostics": {"overrideCount": 0, "errors": []},
        }

    env_tanks_raw = tanks_filter if tanks_filter is not None else os.environ.get("BB_ORGANIZED_ASSETS_TANKS", "")
    env_tanks = {s.strip().lower() for s in env_tanks_raw.split(",") if s.strip()}
    cfg_enabled_tanks = {str(s).strip().lower() for s in (overrides_cfg.get("enabledTanks") or ()) if str(s).strip()}
    cfg_per_tank = overrides_cfg.get("overrides") if isinstance(overrides_cfg.get("overrides"), Mapping) else {}
    include_shared = bool(overrides_cfg.get("includeShared")) or eff_mode == "all"

    index_doc = _load_json_safe(tanks_dir / "index.json") or {}
    legacy_slugs = {d.slug for d in REGISTRY.all_definitions() if d.origin == "legacy"}

    by_source_url: dict[str, dict[str, Any]] = {}
    by_logical: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    enabled_tank_slugs: set[str] = set()

    for t_entry in index_doc.get("tanks") or ():
        if not isinstance(t_entry, Mapping):
            continue
        slug = str(t_entry.get("slug") or "")
        if not slug or slug not in legacy_slugs:
            continue
        tank_manifest = _load_json_safe(tanks_dir / slug / "manifest.json")
        if not tank_manifest:
            if slug in env_tanks or slug in cfg_enabled_tanks or slug in cfg_per_tank:
                errors.append({"slug": slug, "semanticKey": "*", "logical": "", "reason": "missing_tank_manifest"})
            continue

        tank_id = int(tank_manifest.get("tankId") or 0)
        whole_tank_enabled = (
            eff_mode == "all"
            or slug in env_tanks
            or slug in cfg_enabled_tanks
        )
        per_key_cfg = cfg_per_tank.get(slug) if isinstance(cfg_per_tank.get(slug), Mapping) else {}
        assets_map = tank_manifest.get("assets") if isinstance(tank_manifest.get("assets"), Mapping) else {}

        # Report explicit errors if config references unknown semanticKey for this tank
        for req_key, req_cfg in per_key_cfg.items():
            if req_key not in assets_map and (isinstance(req_cfg, Mapping) and req_cfg.get("enabled", True) or req_cfg is True):
                errors.append({"slug": slug, "semanticKey": str(req_key), "logical": "", "reason": "unknown_semantic_key_for_tank"})

        tank_emitted = False
        for skey, entry in assets_map.items():
            if not isinstance(entry, Mapping):
                continue
            entry_cfg = per_key_cfg.get(skey)
            key_enabled = False
            artwork_opt_in = bool(entry.get("artworkOverride"))
            if isinstance(entry_cfg, bool):
                key_enabled = entry_cfg
            elif isinstance(entry_cfg, Mapping):
                key_enabled = bool(entry_cfg.get("enabled", True))
                if "artworkOverride" in entry_cfg:
                    artwork_opt_in = bool(entry_cfg.get("artworkOverride"))
            elif whole_tank_enabled:
                if not entry.get("shared") or include_shared:
                    key_enabled = True
            elif entry.get("overrideEnabled"):
                key_enabled = True

            if not key_enabled:
                continue

            rec, err = _validate_and_build_record(
                tank_id=tank_id,
                slug=slug,
                skey=skey,
                entry=entry,
                base_assets=base_assets,
                require_artwork_flag=True,
                artwork_override_allowed=artwork_opt_in,
            )
            if err or rec is None:
                errors.append(
                    {
                        "slug": slug,
                        "semanticKey": skey,
                        "logical": str(entry.get("logical") or ""),
                        "reason": str(err or "validation_failed"),
                    }
                )
                continue

            tank_emitted = True
            for src_u in entry.get("sourceUrls") or ([rec["sourceUrl"]] if rec.get("sourceUrl") else []):
                if src_u and src_u not in by_source_url:
                    by_source_url[src_u] = dict(rec)
            # Only add byLogical for non-shared assets when unambiguous (or when explicit)
            lg = rec["logical"]
            if lg and (not rec["shared"] or include_shared) and lg not in by_logical:
                by_logical[lg] = dict(rec)

        if tank_emitted:
            enabled_tank_slugs.add(slug)

    payload = {
        "schemaVersion": 1,
        "mode": eff_mode,
        "enabledTanks": sorted(enabled_tank_slugs),
        "bySourceUrl": by_source_url,
        "byLogical": by_logical,
        "songokuCombat": kit_payload(),
        "luffyCombat": luffy_kit(),
        "diagnostics": {
            "overrideCount": len(by_source_url),
            "errors": errors,
        },
    }
    if not env_tanks or "songoku" in env_tanks:
        try:
            presentation = build_songoku_visuals(tanks_dir / "songoku")
        except (OSError, ValueError, KeyError) as exc:
            errors.append({"slug": "songoku", "semanticKey": "v2", "reason": str(exc)})
        else:
            if presentation:
                payload["songokuV2"] = presentation
    if not env_tanks or "luffy" in env_tanks:
        try:
            presentation = build_luffy_visuals(tanks_dir / "luffy")
        except (OSError, ValueError, KeyError) as exc:
            errors.append({"slug": "luffy", "semanticKey": "v2", "reason": str(exc)})
        else:
            if presentation:
                payload["luffyV2"] = presentation
    return payload
