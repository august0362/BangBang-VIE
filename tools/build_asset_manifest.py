#!/usr/bin/env python3
"""Build the deterministic battle asset index/manifest at deployment time.

Sources of truth are the precomputed HTML5 catalogs and tank manifests:

* ``assets/html5/m6_asset_catalog.json``       (88 legacy tanks + runtime)
* ``assets/html5/m81319_tanks_catalog.json``   (3 new tanks + runtime)
* ``assets/html5/m81338_level_looks_catalog.json`` (level looks)
* ``assets/html5/m810_modes_catalog.json``     (battle maps / modes)
* ``assets/html5/m81314_assets_catalog.json``  (PvE map presentation)
* ``assets/tanks/*/manifest.json``             (default appearance + skins)
* ``assets/html5/custom_art_catalog.json``     (custom effects/icons, from tools/art.py)

Output (default ``runtime/asset-manifest``):

* ``index.json``    server-side dependency index (not served to clients)
* ``manifest.json`` client-facing content-addressed object manifest
* ``manifest.json.gz`` pre-compressed manifest
* ``build-report.json`` deterministic validation summary
* ``object-inventory.json`` immutable object inventory for B4 upload/verify
* ``size-report.json`` per-MIME byte/compression/decoded-size report for B1/B4
* ``closure-report.json`` map/effect closure and unsupported-class evidence for B2

No media file is modified or copied. Expensive hashing/validation happens
here, never on a player request.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hash_cache import HashCache  # noqa: E402

SCHEMA = "bb-asset-index/v1"
MANIFEST_SCHEMA = "bb-asset-manifest/v1"
LARGE_BYTES = 65536  # same split as asset-router.js: larger files come from the CDN first
PROTOCOL = 1
CATALOGS = (
    "m6_asset_catalog.json",
    "m81319_tanks_catalog.json",
    "m81338_level_looks_catalog.json",
    "m810_modes_catalog.json",
    "m81314_assets_catalog.json",
)
BATTLE_MAPS = (70, 30, 40, 7, 9, 10, 12, 14, 37, 50, 169, 170,
               1, 4, 17, 18, 19, 20, 21, 34, 35, 36, 80, 81, 130)
MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
    ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav",
    ".json": "application/json", ".map": "application/octet-stream",
    ".swf": "application/x-shockwave-flash", ".wasm": "application/wasm",
}
# Compression is only declared for text/binary formats whose server behaviour is
# verified (deterministic gzip, identity Content-Encoding for already-compressed
# media). Compressing PNG/JPEG/MP3/SWF/WEBP does not pay for itself and risks
# double-encoding at the edge.
COMPRESSIBLE_SUFFIXES = {".json", ".map", ".svg", ".wasm", ".txt", ".css", ".js"}
ALREADY_COMPRESSED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif",
                               ".mp3", ".ogg", ".wav", ".swf"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
CACHE_IMMUTABLE = "public, max-age=31536000, immutable"
OBJECT_SCHEMA = "bb-asset-object-inventory/v1"
SIZE_SCHEMA = "bb-asset-size-report/v1"
CLOSURE_SCHEMA = "bb-asset-closure-report/v1"
FALLBACK_POLICY = {
    "native": "canonical",
    "catalog": "canonical",
    "family": "visual_only",
    "stage": "visual_only",
    "preview": "prohibited_for_battle",
}
# Maps flagged for explicit B1 investigation by the performance contract.
INVESTIGATED_MAPS = {
    "34": "reviewed: mapped via stage31 family visual fallback (previewLogicalPath stage31_gui_m_t)",
    "35": "reviewed: mapped via stage32 family visual fallback (previewLogicalPath stage32_gui_m_t)",
    "36": "reviewed: mapped via stage33 family visual fallback (previewLogicalPath stage33_gui_m_t)",
    "80": "reviewed: entertainment map media fallback (happy_gui_s_t/huanlesai_t)",
    "81": "reviewed: entertainment map media fallback (happy_gui_s_t/huanlesai_t)",
    "130": "reviewed: entertainment fireball scene media; catalog coverage",
}


def _load(path: Path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class AssetIndexBuilder:
    def __init__(self, root: Path, verify_hashes: bool = False):
        self.root = root
        self.assets_dir = root / "assets"
        self.html5_dir = self.assets_dir / "html5"
        self.verify_hashes = verify_hashes
        self.hashes = HashCache(root)
        self.assets: dict[str, dict] = {}
        self.missing_required: list[dict] = []
        self.missing_optional: list[dict] = []
        self.warnings: list[str] = []
        self._id_by_url: dict[str, str] = {}
        self._declared: dict[str, dict] = {}
        # Ownership/closure evidence (report-only; never changes the version).
        self.origins: dict[str, set[str]] = defaultdict(set)
        self.runtime_refs: dict[str, set[str]] = defaultdict(set)
        self.runtime_missing: dict[str, set[str]] = defaultdict(set)
        self.runtime_urls: dict[str, int] = defaultdict(int)
        self.documented_missing: list[dict] = []
        self.provenance: list[dict] = []

    # -- source loading -------------------------------------------------
    def load_catalogs(self) -> dict[str, dict]:
        catalogs = {}
        for path in sorted(self.html5_dir.glob("*.json")):
            try:
                doc = _load(path)
            except (OSError, ValueError) as exc:
                self.warnings.append(f"catalog unreadable: {path.name}: {exc}")
                continue
            if isinstance(doc, dict):
                catalogs[path.name] = doc
        return catalogs

    def load_tank_manifests(self) -> dict[int, dict]:
        tanks: dict[int, dict] = {}
        for path in sorted((self.assets_dir / "tanks").glob("*/manifest.json")):
            try:
                doc = _load(path)
            except (OSError, ValueError) as exc:
                self.warnings.append(f"tank manifest unreadable: {path}: {exc}")
                continue
            tank_id = doc.get("tankId")
            if isinstance(tank_id, int):
                tanks[tank_id] = doc
        return tanks

    # -- object index ---------------------------------------------------
    def _disk_path(self, url: str) -> Path | None:
        clean = url.split("?", 1)[0].strip()
        if not clean:
            return None
        if clean.startswith("/rez/"):
            return self.assets_dir / "rez" / clean[len("/rez/"):]
        if clean.startswith("/html5/"):
            return self.assets_dir / "html5" / clean[len("/html5/"):]
        if clean.startswith("/organized-assets/"):
            return self.assets_dir / clean[len("/organized-assets/"):]
        if clean.startswith("/entertainment-assets/"):
            return self.assets_dir / "entertainment" / clean[len("/entertainment-assets/"):]
        candidate = self.assets_dir / "html5" / clean.lstrip("/")
        if candidate.is_file():
            return candidate
        return self.assets_dir / clean.lstrip("/")

    def _mime(self, url: str) -> str:
        return MIME.get(Path(url.split("?", 1)[0]).suffix.lower(), "application/octet-stream")

    def add_urls(self, urls, *, required: bool, origin: str) -> list[str]:
        ids: list[str] = []
        for url in urls or ():
            if not isinstance(url, str) or not url.strip():
                continue
            url = url.strip()
            legacy_swf = url.split("?", 1)[0].lower().endswith(".swf")
            if legacy_swf:
                # Provenance-only: the HTML5 client consumes converted atlases,
                # never the Flash originals. Existing SWF must never satisfy
                # HTML5 battle readiness, so it stays out of the served manifest.
                disk = self._disk_path(url)
                self.provenance.append({"url": url, "origin": origin,
                                        "present": bool(disk is not None and disk.is_file())})
                continue
            existing = self._id_by_url.get(url)
            if existing:
                self.origins[existing].add(origin)
                ids.append(existing)
                continue
            disk = self._disk_path(url)
            if disk is None or not disk.is_file():
                record = {"url": url, "origin": origin}
                (self.missing_required if required else self.missing_optional).append(record)
                continue
            declared = self._declared.get(url) or {}
            sha = declared.get("sha256")
            if self.verify_hashes and sha:
                actual = self.hashes.sha256(disk)
                if actual != sha:
                    self.missing_required.append({"url": url, "origin": origin, "reason": "sha256_mismatch"})
                    continue
            if not sha:
                sha = self.hashes.sha256(disk)
            asset_id = sha[:16]
            suffix = 17
            while asset_id in self.assets and self.assets[asset_id]["sha256"] != sha:
                asset_id = sha[:suffix]
                suffix += 1
            self.assets[asset_id] = {
                "sha256": sha,
                "url": url,
                "bytes": int(declared.get("bytes") or disk.stat().st_size),
                "type": self._mime(url),
            }
            self._id_by_url[url] = asset_id
            self.origins[asset_id].add(origin)
            ids.append(asset_id)
        return ids

    def _logical_ids(self, logicals, *, origin: str) -> list[str]:
        ids = []
        for logical in logicals or ():
            record = self._declared.get(str(logical))
            if not record or not record.get("url"):
                continue
            url = record["url"]
            # SWF logicals are provenance/optional (HTML5 consumes converted
            # atlases); every declared non-SWF logical is a required dependency.
            legacy_swf = url.split("?", 1)[0].lower().endswith(".swf")
            ids.extend(self.add_urls([url], required=not legacy_swf, origin=origin))
        return ids

    # -- dependency closure --------------------------------------------
    def _closure(self, typed_ids: dict, runtime: dict, seen: set | None = None) -> list[str]:
        ids: list[str] = []
        seen = seen or set()
        for kind, values in (typed_ids or {}).items():
            if not isinstance(values, list):
                continue
            table = runtime.get(kind) or {}
            for value in values:
                key = str(value)
                self.runtime_refs[kind].add(key)
                if not isinstance(table, dict) or key not in table:
                    self.runtime_missing[kind].add(key)
                token = (kind, key)
                if token in seen:
                    continue
                seen.add(token)
                record = table.get(key) if isinstance(table, dict) else None
                if not isinstance(record, dict):
                    continue
                asset_urls = record.get("assetUrls") or ()
                audio_urls = record.get("audioUrls") or ()
                self.runtime_urls[kind] += len(asset_urls) + len(audio_urls)
                ids.extend(self.add_urls(asset_urls, required=True,
                                         origin=f"runtime:{kind}:{key}"))
                ids.extend(self.add_urls(audio_urls, required=True,
                                         origin=f"runtime:{kind}:{key}"))
                nested = record.get("typedIds")
                if nested:
                    ids.extend(self._closure(nested, runtime, seen))
        return ids

    def _entry_ids(self, record: dict, runtime: dict) -> list[str]:
        ids = self.add_urls(record.get("assetUrls") or (), required=True, origin="dependency")
        ids.extend(self.add_urls(record.get("audioUrls") or (), required=True, origin="dependency"))
        ids.extend(self._logical_ids(record.get("logicalResources") or (), origin="logical"))
        ids.extend(self._closure(record.get("typedIds") or {}, runtime))
        return _uniq(ids)

    def _public_media(self, battle: dict) -> tuple[dict, dict, list]:
        """Ship public UI and on-demand media without adding them to any battle ACK."""
        by_hash = {value["sha256"]: key for key, value in battle.items()}
        paths, extra, large = {}, {}, []
        roots = [(self.assets_dir / "rez", "/rez/"),
                 (self.assets_dir / "entertainment", "/entertainment-assets/")]
        roots.extend((p, f"/html5/{p.name}/") for p in sorted(self.html5_dir.glob("assets*"))
                     if p.is_dir() and not p.is_symlink())
        candidates = [(p, "/html5/" + p.name) for p in sorted(self.html5_dir.glob("m*.json"))
                      if p.name.endswith("_catalog.json") or p.name == "m72_buff_texts.json"]
        for root, prefix in roots:
            for path in sorted(root.rglob("*")):
                if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".mp3", ".ogg", ".wav", ".map", ".json"}:
                    candidates.append((path, prefix + path.relative_to(root).as_posix()))
        allowed_dirs = {}
        assets_root = self.assets_dir.resolve()
        for path, url in candidates:
            if path.parent not in allowed_dirs:
                allowed_dirs[path.parent] = path.parent.resolve().is_relative_to(assets_root)
            if (not path.is_file() or path.is_symlink() or not path.stat().st_size
                    or not allowed_dirs[path.parent]):
                continue
            sha = self.hashes.sha256(path)
            key = by_hash.get(sha)
            if key is not None and key in battle and battle[key]["url"] == url:
                continue
            paths[url] = sha
            if path.stat().st_size > LARGE_BYTES:
                large.append(url)
            if key is None:
                by_hash[sha] = sha
                extra[sha] = {"sha256": sha, "url": url, "bytes": path.stat().st_size, "type": self._mime(url)}
        return paths, extra, sorted(large)

    # -- build -----------------------------------------------------------
    def build(self) -> dict:
        catalogs = self.load_catalogs()
        tank_manifests = self.load_tank_manifests()

        # Global logical -> declared asset record (for logicalResources).
        for doc in catalogs.values():
            records = doc.get("assets") if isinstance(doc, dict) else None
            if not isinstance(records, dict):
                continue
            for logical, record in records.items():
                if not isinstance(record, dict):
                    continue
                url = record.get("url")
                if not url:
                    continue
                if not record.get("sha256"):
                    continue
                current = self._declared.get(str(logical))
                if current is None or (not current.get("url") and url):
                    self._declared[str(logical)] = record

        docs = []
        for name in ("m6_asset_catalog.json", "m81319_tanks_catalog.json", "m81338_level_looks_catalog.json"):
            doc = catalogs.get(name)
            if doc and isinstance(doc.get("dependencyManifests"), dict):
                docs.append((name, doc["dependencyManifests"]))
        merged_runtime: dict[str, dict] = {}
        for _name, deps in docs:
            for kind, table in (deps.get("runtime") or {}).items():
                if isinstance(table, dict):
                    merged_runtime.setdefault(kind, {}).update(table)

        tanks: dict[str, dict] = {}
        for name, deps in docs:
            for tank_id, entry in (deps.get("tanks") or {}).items():
                if not isinstance(entry, dict):
                    continue
                target = tanks.setdefault(str(tank_id), {"base": {}, "skins": {}})
                for ext, record in (entry.get("baseByExternal") or {}).items():
                    if isinstance(record, dict):
                        target["base"][str(ext)] = self._entry_ids(record, merged_runtime)
                for ext, record in (entry.get("skins") or {}).items():
                    if isinstance(record, dict):
                        target["skins"][str(ext)] = self._entry_ids(record, merged_runtime)

        # Level looks (m81338) carry their own dependency records.
        level_doc = catalogs.get("m81338_level_looks_catalog.json") or {}
        for target in level_doc.get("targets") or ():
            if not isinstance(target, dict):
                continue
            tank_id = target.get("tankId")
            ext = target.get("externalId")
            dep = target.get("dependency")
            if isinstance(tank_id, int) and ext is not None and isinstance(dep, dict):
                entry = tanks.setdefault(str(tank_id), {"base": {}, "skins": {}})
                entry["skins"][str(ext)] = self._entry_ids(dep, merged_runtime)

        # Custom effects and icons (art_src/ -> tools/art.py). "tanks" lists what one skin needs.
        for tank_id, skins in ((catalogs.get("custom_art_catalog.json") or {}).get("tanks") or {}).items():
            entry = tanks.get(str(tank_id))
            for ext, logicals in (skins.items() if entry else ()):
                kind = "base" if str(ext) in entry["base"] else "skins"
                # A skin made by the client alone wears its own art on top of the tank's first look.
                own = entry[kind].get(str(ext)) or next(iter(entry["base"].values()), [])
                entry[kind][str(ext)] = _uniq(list(own) + self._logical_ids(logicals, origin="custom-art"))

        # Default appearance + declared skins from tank manifests.
        for tank_id, manifest in tank_manifests.items():
            entry = tanks.get(str(tank_id))
            if entry is None:
                continue
            appearances = manifest.get("appearances") or {}
            default = appearances.get("default")
            if default is not None:
                entry["default"] = str(default)
            for skin in appearances.get("skins") or ():
                entry.setdefault("skins", {})
                if str(skin) not in entry["skins"] and str(default) in entry["base"]:
                    entry["skins"][str(skin)] = list(entry["base"][str(default)])

        maps: dict[str, list[str]] = {}
        map_meta: dict[str, dict] = {}
        rank = {"preview": 1, "stage": 2, "family": 3, "catalog": 4, "native": 5}

        def map_merge(map_id, ids, source):
            if not ids:
                return
            key = str(map_id)
            maps[key] = _uniq(list(maps.get(key) or ()) + list(ids))
            meta = map_meta.setdefault(key, {"coverage": "preview", "sources": []})
            if source not in meta["sources"]:
                meta["sources"].append(source)
            if rank.get(source, 0) > rank.get(meta["coverage"], 0):
                meta["coverage"] = source

        for _name, deps in docs:
            for map_id, record in (deps.get("maps") or {}).items():
                if isinstance(record, dict):
                    map_merge(map_id, self._entry_ids(record, merged_runtime), "native")
        mode_doc = catalogs.get("m810_modes_catalog.json") or {}
        for map_id, record in (mode_doc.get("dependencies") or {}).items():
            if not isinstance(record, dict):
                continue
            for miss in record.get("missing") or ():
                if not isinstance(miss, dict):
                    continue
                self.documented_missing.append({
                    "map": str(map_id),
                    "kind": miss.get("kind"),
                    "id": miss.get("id"),
                    "reason": miss.get("reason"),
                    "native_resolution": (miss.get("nativeResolution") or {}).get("status"),
                })
            ids = self._logical_ids(record.get("logicalResources") or (), origin="logical")
            ids.extend(self._closure(record.get("typedIds") or {}, merged_runtime))
            map_merge(map_id, ids, "catalog")
        map_doc = catalogs.get("m81314_assets_catalog.json") or {}
        for map_id, record in (map_doc.get("maps") or {}).items():
            if not isinstance(record, dict):
                continue
            logicals = []
            for field in ("background", "sky", "minimap", "gui"):
                value = record.get(field)
                if isinstance(value, dict) and value.get("logical"):
                    logicals.append(value["logical"])
            map_merge(map_id, self._logical_ids(logicals, origin="map"), "catalog")

        # Battle-map fallback: exact stage<N> family, prebattle preview, and the
        # mapped presentation family (e.g. map 34 -> stage31*).
        m3_doc = catalogs.get("m3_asset_catalog.json") or {}
        m3_maps = m3_doc.get("maps") or {}
        logical_by_name = {}
        for logical, record in self._declared.items():
            url = record.get("url")
            if url:
                logical_by_name[logical] = url
        for map_id in BATTLE_MAPS:
            key = str(map_id)
            exact = {f"stage{map_id}.jpg", f"stage{map_id}_sky.png",
                     f"stage{map_id}_small.jpg", f"data{map_id}.map",
                     f"stage{map_id}_gui_t.jpg"}
            candidates = [url for logical, url in logical_by_name.items()
                          if logical.rsplit("/", 1)[-1] in exact]
            map_merge(key, self.add_urls(candidates, required=False, origin=f"map:{map_id}"), "stage")
            preview = m3_maps.get(key) or {}
            preview_url = (preview.get("preview") or {}).get("url")
            map_merge(key, self.add_urls([preview_url], required=False, origin=f"preview:{map_id}"), "preview")
            preview_logical = str(preview.get("previewLogicalPath") or "")
            family = preview_logical.rsplit("/", 1)[-1].split("_", 1)[0]
            if family.startswith("stage") and family != f"stage{map_id}":
                family_urls = [url for logical, url in logical_by_name.items()
                               if logical.startswith(f"zh_CN/map/{family}")
                               and not logical.lower().endswith(".swf")]
                map_merge(key, self.add_urls(family_urls, required=False,
                                             origin=f"family:{family}"), "family")
            if map_id in (80, 81):
                media = [f"/entertainment-assets/maps/stage{map_id}.jpg",
                         f"/entertainment-assets/maps/stage{map_id}_sky.png",
                         f"/entertainment-assets/maps/stage{map_id}_small.jpg",
                         "/entertainment-assets/maps/happy_gui_s_t.jpg",
                         "/entertainment-assets/maps/huanlesai_t.jpg"]
                map_merge(key, self.add_urls(media, required=False, origin="entertainment"),
                          "catalog")
            if map_id == 130:
                media = ["/entertainment-assets/scene/dahuoqiu.png",
                         "/entertainment-assets/scene/putonghuoqiu.png",
                         "/entertainment-assets/scene/fantandun.png",
                         "/entertainment-assets/scene/hezi.png",
                         "/entertainment-assets/scene/zhuanpan.png",
                         "/entertainment-assets/ui/img_fire_active_t.png",
                         "/entertainment-assets/ui/img_fireball_active_t.png"]
                map_merge(key, self.add_urls(media, required=False, origin="entertainment"),
                          "catalog")

        modes: dict[str, list[str]] = {}
        for choice in mode_doc.get("mapChoices") or ():
            if not isinstance(choice, dict):
                continue
            mode = choice.get("mode")
            map_id = choice.get("mapId")
            if isinstance(mode, str) and map_id is not None:
                modes[mode] = _uniq(list(modes.get(mode) or ()) + list(maps.get(str(map_id)) or ()))
        # Prune unreferenced assets.
        referenced = set()
        for entry in tanks.values():
            for group in ("base", "skins"):
                for ids in entry.get(group, {}).values():
                    referenced.update(ids)
        for ids in maps.values():
            referenced.update(ids)
        for ids in modes.values():
            referenced.update(ids)
        assets = {key: value for key, value in self.assets.items() if key in referenced}

        self._fill_tank_defaults(tanks)

        source_hashes = {}
        for name in sorted(catalogs):
            path = self.html5_dir / name
            if path.is_file():
                source_hashes[name] = _sha256_file(path)
        for key in list(map_meta):
            map_meta[key]["count"] = len(maps.get(key) or ())
        media, extra, large = self._public_media(assets)
        core = {"public_media": media, "large_media": large, "schema": SCHEMA, "protocol": PROTOCOL, "assets": assets,
                "tanks": tanks, "maps": maps, "modes": modes,
                "map_meta": map_meta, "sources": source_hashes}
        version = hashlib.sha256(_canonical(core).encode("utf-8")).hexdigest()
        index = dict(core, version=version, generated_ms=_now_ms())
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "public_media": media,
            "large_media": large,
            "version": version,
            "protocol": PROTOCOL,
            "assets": {
                key: {"u": value["url"], "s": value["sha256"], "b": value["bytes"], "t": value["type"]}
                for key, value in sorted(assets.items())
            },
        }
        missing_required = _dedupe_by_url(self.missing_required)
        missing_optional = _dedupe_by_url(self.missing_optional)
        documented_missing = _dedupe_documented(self.documented_missing)

        classification = self._classify(assets, tanks, maps, modes)
        inventory = self._object_inventory({**assets, **extra})
        for item in inventory["objects"]:
            if item["asset_id"] in extra:
                item["object_only"] = True
        size_report = self._size_report(inventory)
        closure_report = self._closure_report(maps, map_meta, assets, documented_missing)

        report = {
            "schema": "bb-asset-build-report/v1",
            "version": version,
            "generated_ms": index["generated_ms"],
            "asset_count": len(assets),
            "tank_count": len(tanks),
            "map_count": len(maps),
            "mode_count": len(modes),
            "map_coverage": {
                level: sorted(key for key, meta in map_meta.items() if meta["coverage"] == level)
                for level in ("native", "catalog", "family", "stage", "preview")
            },
            "missing_required": missing_required,
            "missing_optional": missing_optional[:200],
            "missing_optional_count": len(missing_optional),
            "missing_optional_by_type": _count_by_suffix(missing_optional),
            "classification": {
                "assets_total": classification["assets_total"],
                "assets_with_owner": classification["assets_with_owner"],
                "unclassified_count": len(classification["unclassified"]),
                "by_owner": classification["by_owner"],
                "provenance_swf_count": closure_report["provenance"]["unique_count"],
            },
            "size": size_report["totals"],
            "compression": size_report["compression"],
            "closure_summary": closure_report["summary"],
            "unsupported_classes": closure_report["unsupported_classes"],
            "object_inventory": {
                "artifact": "object-inventory.json",
                "objects": inventory["totals"]["objects"],
                "unique_sha256": inventory["totals"]["unique_sha256"],
                "raw_bytes": inventory["totals"]["raw_bytes"],
            },
            "warnings": self.warnings,
        }
        artifacts = {
            "object_inventory": inventory,
            "size_report": size_report,
            "closure_report": closure_report,
        }
        return {"index": index, "manifest": manifest, "report": report,
                "artifacts": artifacts, "classification": classification}

    # -- B1 evidence artifacts ------------------------------------------
    def _classify(self, assets: dict, tanks: dict, maps: dict, modes: dict) -> dict:
        tank_ids: set[str] = set()
        map_ids: set[str] = set()
        mode_ids: set[str] = set()
        for entry in tanks.values():
            for group in ("base", "skins"):
                for ids in (entry.get(group) or {}).values():
                    tank_ids.update(ids)
        for ids in maps.values():
            map_ids.update(ids)
        for ids in modes.values():
            mode_ids.update(ids)

        by_owner: dict[str, int] = defaultdict(int)
        unclassified: list[str] = []
        provenance: list[str] = []
        for asset_id, record in assets.items():
            tags = []
            if asset_id in tank_ids:
                tags.append("tank")
            if asset_id in map_ids:
                tags.append("map")
            if asset_id in mode_ids:
                tags.append("mode")
            if not tags:
                unclassified.append(asset_id)
            for tag in tags:
                by_owner[tag] += 1
            url = str(record.get("url") or "").split("?", 1)[0].lower()
            if url.endswith(".swf"):
                provenance.append(asset_id)
        return {
            "assets_total": len(assets),
            "assets_with_owner": len(assets) - len(unclassified),
            "unclassified": sorted(unclassified),
            "by_owner": {key: by_owner[key] for key in sorted(by_owner)},
            "provenance_swf": {"count": len(provenance),
                               "asset_ids": sorted(provenance)},
        }

    def _object_inventory(self, assets: dict) -> dict:
        objects = []
        raw_total = 0
        gzip_total = 0
        compressible_raw = 0
        for asset_id, record in assets.items():
            sha = record["sha256"]
            url = record["url"]
            suffix = Path(url.split("?", 1)[0]).suffix.lower()
            entry = {
                "asset_id": asset_id,
                "sha256": sha,
                "object_path": f"objects/{sha[:2]}/{sha}",
                "url": url,
                "bytes": int(record["bytes"]),
                "type": record["type"],
                "cache_control": CACHE_IMMUTABLE,
            }
            if suffix in COMPRESSIBLE_SUFFIXES:
                disk = self._disk_path(url)
                if disk is not None and disk.is_file():
                    candidate = len(gzip.compress(disk.read_bytes(), 6))
                    if candidate < entry["bytes"]:
                        entry["content_encoding"] = "gzip"
                        entry["gzip_bytes"] = candidate
                        gzip_total += candidate
                        compressible_raw += entry["bytes"]
                    else:
                        entry["content_encoding"] = "identity"
                else:
                    entry["content_encoding"] = "identity"
            else:
                entry["content_encoding"] = "identity"
            objects.append(entry)
            raw_total += entry["bytes"]
        objects.sort(key=lambda item: (item["sha256"], item["asset_id"]))
        return {
            "schema": OBJECT_SCHEMA,
            "object_path_template": "objects/{sha256[0:2]}/{sha256}",
            "cache_control": CACHE_IMMUTABLE,
            "totals": {
                "objects": len(objects),
                "unique_sha256": len({item["sha256"] for item in objects}),
                "raw_bytes": raw_total,
                "compressible_raw_bytes": compressible_raw,
                "gzip_bytes": gzip_total,
            },
            "objects": objects,
        }

    def _size_report(self, inventory: dict) -> dict:
        by_type: dict[str, dict] = defaultdict(lambda: {
            "count": 0, "raw_bytes": 0, "gzip_bytes": 0, "gzip_count": 0,
            "decoded_estimate_bytes": 0, "decoded_known": 0, "decoded_unknown": 0,
        })
        for entry in inventory["objects"]:
            bucket = by_type[entry["type"]]
            bucket["count"] += 1
            bucket["raw_bytes"] += entry["bytes"]
            if entry["content_encoding"] == "gzip":
                bucket["gzip_count"] += 1
                bucket["gzip_bytes"] += entry["gzip_bytes"]
            suffix = Path(entry["url"].split("?", 1)[0]).suffix.lower()
            if suffix in IMAGE_SUFFIXES:
                dims = _image_dims(self._disk_path(entry["url"]))
                if dims:
                    bucket["decoded_estimate_bytes"] += dims[0] * dims[1] * 4
                    bucket["decoded_known"] += 1
                else:
                    bucket["decoded_unknown"] += 1
        ordered = {key: by_type[key] for key in sorted(by_type)}
        totals = {
            "count": sum(v["count"] for v in ordered.values()),
            "raw_bytes": sum(v["raw_bytes"] for v in ordered.values()),
            "gzip_bytes": sum(v["gzip_bytes"] for v in ordered.values()),
            "decoded_estimate_bytes": sum(v["decoded_estimate_bytes"] for v in ordered.values()),
            "decoded_known": sum(v["decoded_known"] for v in ordered.values()),
            "decoded_unknown": sum(v["decoded_unknown"] for v in ordered.values()),
        }
        return {
            "schema": SIZE_SCHEMA,
            "compression": {
                "method": "gzip",
                "gzip_suffixes": sorted(COMPRESSIBLE_SUFFIXES),
                "identity_suffixes": sorted(ALREADY_COMPRESSED_SUFFIXES),
                "policy": ("gzip only for text/binary map-like formats with verified "
                           "byte savings and server Content-Encoding; already-compressed "
                           "media is served with identity encoding"),
                "compressible_raw_bytes": inventory["totals"]["compressible_raw_bytes"],
                "gzip_bytes": totals["gzip_bytes"],
                "saved_bytes": inventory["totals"]["compressible_raw_bytes"] - totals["gzip_bytes"],
            },
            "decoded_size": {
                "estimate_bytes": totals["decoded_estimate_bytes"],
                "known_images": totals["decoded_known"],
                "unknown_images": totals["decoded_unknown"],
                "method": "width*height*4 for decoded RGBA image estimates",
            },
            "totals": totals,
            "by_type": ordered,
        }

    def _closure_report(self, maps: dict, map_meta: dict, assets: dict,
                        documented_missing: list[dict]) -> dict:
        map_entries: dict[str, dict] = {}
        for key in sorted(map_meta, key=_sort_key):
            meta = map_meta[key]
            ids = maps.get(key) or []
            swf = [asset_id for asset_id in ids
                   if str((assets.get(asset_id) or {}).get("url") or "")
                   .split("?", 1)[0].lower().endswith(".swf")]
            coverage = str(meta.get("coverage") or "unknown")
            entry = {
                "map_id": key,
                "coverage": coverage,
                "sources": list(meta.get("sources") or []),
                "asset_count": len(ids),
                "provenance_swf": len(swf),
                "fallback_class": FALLBACK_POLICY.get(coverage, "unknown"),
                "visual_verified": False,
            }
            if key in INVESTIGATED_MAPS:
                entry["investigation"] = INVESTIGATED_MAPS[key]
            map_entries[key] = entry
        runtime = {}
        for kind in sorted(self.runtime_refs):
            refs = self.runtime_refs[kind]
            missing = self.runtime_missing.get(kind) or set()
            runtime[kind] = {
                "keys_referenced": len(refs),
                "keys_resolved": len(refs) - len(missing),
                "keys_unresolved": len(missing),
                "unresolved_ids": sorted(missing, key=_sort_key)[:50],
                "url_count": int(self.runtime_urls.get(kind, 0)),
            }
        by_coverage = {
            level: [key for key, entry in map_entries.items() if entry["coverage"] == level]
            for level in ("native", "catalog", "family", "stage", "preview")
        }
        provenance: dict[str, bool] = {}
        for record in self.provenance:
            url = record.get("url")
            if url is not None:
                provenance[url] = provenance.get(url, False) or bool(record.get("present"))
        provenance_block = {
            "unique_count": len(provenance),
            "present_on_disk_count": sum(1 for value in provenance.values() if value),
            "missing_count": sum(1 for value in provenance.values() if not value),
            "missing_sample": sorted(url for url, present in provenance.items() if not present)[:50],
        }
        return {
            "schema": CLOSURE_SCHEMA,
            "fallback_policy": dict(FALLBACK_POLICY),
            "summary": {
                "maps": len(map_entries),
                "by_coverage": by_coverage,
                "investigated": sorted(k for k in map_entries if k in INVESTIGATED_MAPS),
                "visual_verified": 0,
            },
            "maps": map_entries,
            "runtime": runtime,
            "provenance": provenance_block,
            "documented_missing": documented_missing,
            "unsupported_classes": self._unsupported_classes(documented_missing),
        }

    def _unmapped_and_partial(self):
        unmapped = []
        partial = {}
        for kind in sorted(self.runtime_refs):
            refs = self.runtime_refs[kind]
            missing = self.runtime_missing.get(kind) or set()
            resolved = len(refs) - len(missing)
            if refs and resolved == 0:
                unmapped.append(kind)
            elif missing:
                partial[kind] = {
                    "referenced": len(refs),
                    "unresolved": len(missing),
                    "unresolved_ids": sorted(missing, key=_sort_key)[:50],
                }
        return unmapped, partial

    def _unsupported_classes(self, documented_missing: list[dict]) -> list[dict]:
        classes: list[dict] = []
        provenance: dict[str, bool] = {}
        for record in self.provenance:
            url = record.get("url")
            if url is not None:
                provenance[url] = provenance.get(url, False) or bool(record.get("present"))
        present = sum(1 for value in provenance.values() if value)
        missing = len(provenance) - present
        classes.append({
            "class": "legacy_swf_provenance",
            "reason": ("HTML5 client consumes converted atlases; SWF is "
                       "provenance/optional and never satisfies HTML5 readiness"),
            "referenced_count": len(provenance),
            "present_on_disk_count": present,
            "missing_count": missing,
        })
        unmapped, partial = self._unmapped_and_partial()
        if unmapped:
            classes.append({
                "class": "unmapped_runtime_kind",
                "kinds": unmapped,
                "reason": ("typedIds reference runtime tables absent from "
                           "dependencyManifests.runtime; assets reach the manifest "
                           "via map logicalResources or are documented native cases"),
                "unresolved_counts": {kind: len(self.runtime_refs[kind]) for kind in unmapped},
            })
        if partial:
            classes.append({
                "class": "partial_runtime_closure",
                "kinds": sorted(partial),
                "reason": ("runtime table exists but specific typedIds are absent; "
                           "may be native defaults or documented template fallbacks"),
                "detail": partial,
            })
        if documented_missing:
            classes.append({
                "class": "documented_template_row_missing",
                "reason": "catalog declares an intentional native fallback; see documented_missing",
                "items": documented_missing[:100],
            })
        return classes

    def verify_objects(self, result: dict) -> dict:
        checked = 0
        missing: list[dict] = []
        size_mismatch: list[dict] = []
        for asset_id, record in (result["manifest"].get("assets") or {}).items():
            disk = self._disk_path(record["u"])
            if disk is None or not disk.is_file():
                missing.append({"asset_id": asset_id, "url": record["u"]})
                continue
            checked += 1
            actual = disk.stat().st_size
            if actual != int(record["b"]):
                size_mismatch.append({"asset_id": asset_id, "url": record["u"],
                                      "expected": int(record["b"]), "actual": actual})
        return {
            "version": result["manifest"]["version"],
            "checked": checked,
            "missing_count": len(missing),
            "size_mismatch_count": len(size_mismatch),
            "missing": missing[:50],
            "size_mismatch": size_mismatch[:50],
        }

    def _fill_tank_defaults(self, tanks: dict) -> None:
        for entry in tanks.values():
            base = entry.get("base") or {}
            if "default" not in entry and base:
                entry["default"] = next(iter(base))
            if entry.get("default") not in base and base:
                entry["default"] = next(iter(base))


def _dedupe_by_url(records) -> list:
    seen = set()
    out = []
    for record in records:
        url = record.get("url")
        if url in seen:
            continue
        seen.add(url)
        out.append(record)
    return out


def _dedupe_documented(records) -> list:
    seen = set()
    out = []
    for record in records:
        key = (record.get("map"), record.get("kind"), record.get("id"), record.get("reason"))
        if key in seen:
            continue
        seen.add(key)
        out.append(record)
    out.sort(key=lambda r: (_sort_key(r.get("map")), str(r.get("kind")), _sort_key(r.get("id"))))
    return out


def _count_by_suffix(records) -> dict:
    counts: dict[str, int] = defaultdict(int)
    for record in records:
        suffix = Path(str(record.get("url") or "").split("?", 1)[0]).suffix.lower()
        counts[suffix or "<none>"] += 1
    return {key: counts[key] for key in sorted(counts)}


def _sort_key(value):
    try:
        return (0, int(value))
    except (TypeError, ValueError):
        return (1, str(value))


def _image_dims(path: Path | None):
    if path is None or not path.is_file():
        return None
    try:
        with path.open("rb") as handle:
            head = handle.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
                return int.from_bytes(head[6:8], "little"), int.from_bytes(head[8:10], "little")
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                return _webp_dims(head)
            if head[:2] == b"\xff\xd8":
                handle.seek(2)
                while True:
                    marker = handle.read(2)
                    if len(marker) < 2:
                        return None
                    if marker[0] != 0xFF:
                        handle.seek(-1, 1)
                        continue
                    code = marker[1]
                    if code in (0xD8, 0xD9) or 0xD0 <= code <= 0xD7 or code == 0x01:
                        continue
                    length_bytes = handle.read(2)
                    if len(length_bytes) < 2:
                        return None
                    segment = int.from_bytes(length_bytes, "big")
                    if code in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        data = handle.read(5)
                        if len(data) < 5:
                            return None
                        height = int.from_bytes(data[1:3], "big")
                        width = int.from_bytes(data[3:5], "big")
                        return width, height
                    handle.seek(segment - 2, 1)
    except OSError:
        return None


def _webp_dims(head: bytes):
    if len(head) < 30:
        return None
    chunk = head[12:16]
    if chunk == b"VP8X":
        width = 1 + int.from_bytes(head[24:27], "little")
        height = 1 + int.from_bytes(head[27:30], "little")
        return width, height
    if chunk == b"VP8L" and head[20] == 0x2F:
        b0, b1, b2, b3, b4 = head[21:26]
        width = 1 + (((b2 & 0x3F) << 8) | b1)
        height = 1 + (((b4 & 0xF) << 10) | (b3 << 2) | ((b2 & 0xC0) >> 6))
        return width, height
    if chunk == b"VP8 " and head[23:26] == b"\x9d\x01\x2a":
        width = int.from_bytes(head[26:28], "little") & 0x3FFF
        height = int.from_bytes(head[28:30], "little") & 0x3FFF
        return width, height
    return None


def _uniq(values) -> list:
    seen = set()
    out = []
    for value in values:
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _now_ms() -> int:
    import time
    return int(time.time() * 1000)


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _prune_versions(directory: Path, pattern: str, keep: int = 8) -> None:
    """Keep recent immutable releases so active matches can finish."""
    files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in files[keep:]:
        for candidate in (path, path.with_name(path.name + ".gz")):
            try:
                candidate.unlink()
            except OSError:
                pass


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--out", default=None)
    parser.add_argument("--check", action="store_true", help="validate only; write nothing")
    parser.add_argument("--verify-hashes", action="store_true",
                        help="re-hash catalog-declared assets instead of trusting build-time sha256")
    parser.add_argument("--verify-objects", action="store_true",
                        help="verify every manifest asset resolves to a local file with matching size")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    out = Path(args.out).resolve() if args.out else root / "runtime" / "asset-manifest"
    builder = AssetIndexBuilder(root, verify_hashes=args.verify_hashes)
    result = builder.build()
    builder.hashes.save()
    report = result["report"]
    if report["missing_required"]:
        print(json.dumps({"ok": False, "errors": report["missing_required"][:40],
                          "error_count": len(report["missing_required"])}, ensure_ascii=False))
        return 1
    if args.verify_objects:
        objects = builder.verify_objects(result)
        if objects["missing_count"] or objects["size_mismatch_count"]:
            print(json.dumps({"ok": False, "verify_objects": objects}, ensure_ascii=False))
            return 1
    if not args.check:
        index_text = _canonical(result["index"])
        manifest_text = _canonical(result["manifest"])
        version = result["manifest"]["version"]
        _write_atomic(out / "index.json", index_text)
        _write_atomic(out / f"index-{version}.json", index_text)
        _write_atomic(out / "manifest.json", manifest_text)
        _write_atomic(out / f"manifest-{version}.json", manifest_text)
        _write_atomic(out / "build-report.json",
                      json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        for name, document in (
            ("object-inventory.json", result["artifacts"]["object_inventory"]),
            ("size-report.json", result["artifacts"]["size_report"]),
            ("closure-report.json", result["artifacts"]["closure_report"]),
        ):
            _write_atomic(out / name,
                          json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        for target in ("manifest.json.gz", f"manifest-{version}.json.gz"):
            with gzip.GzipFile(filename=str(out / target), mode="wb", mtime=0) as handle:
                handle.write(manifest_text.encode("utf-8"))
        _prune_versions(out, "manifest-*.json", keep=8)
        _prune_versions(out, "index-*.json", keep=4)
    summary = {key: value for key, value in report.items()
               if key not in ("missing_optional", "closure_summary", "unsupported_classes")}
    print(json.dumps({"ok": True, "written": not args.check, "output": str(out), **summary},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
