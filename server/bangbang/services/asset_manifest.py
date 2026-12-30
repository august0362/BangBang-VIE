"""Battle asset requirements from the build-time asset index.

The index is produced by ``tools/build_asset_manifest.py``. Runtime work is
limited to a small dictionary lookup per participant and a bounded LRU cache;
no file hashing, catalog scan, or manifest generation happens per request.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import threading

from bangbang.application.paths import ROOT

DEFAULT_DIR = ROOT / "runtime" / "asset-manifest"
PROTOCOL = 1
CACHE_LIMIT = 256


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    return value if low <= value <= high else default


def asset_base_url() -> str:
    """Public asset base URL (R2/CDN in production, empty for same-origin)."""
    return (os.environ.get("BB_ASSET_BASE_URL") or "").rstrip("/")


def readiness_timeout() -> float:
    return float(_env_int("BB_ASSET_READY_TIMEOUT", 18, 1, 120))


class AssetManifestError(RuntimeError):
    pass


class AssetResolver:
    def __init__(self, directory: str | Path | None = None):
        self._directory = Path(directory or os.environ.get("BB_ASSET_MANIFEST_DIR") or DEFAULT_DIR)
        self._lock = threading.Lock()
        self._index: dict | None = None
        self._closure: dict | None = None
        self._cache: "OrderedDict[str, dict]" = OrderedDict()
        self._resolved = 0
        self._cache_hits = 0

    @property
    def directory(self) -> Path:
        return self._directory

    # -- loading --------------------------------------------------------
    def _load(self) -> dict:
        if self._index is not None:
            return self._index
        with self._lock:
            if self._index is not None:
                return self._index
            path = self._directory / "index.json"
            pinned = (os.environ.get("BB_ASSET_MANIFEST_VERSION") or "").strip()
            if pinned:
                candidate = self._directory / f"index-{pinned}.json"
                if candidate.is_file():
                    path = candidate
            try:
                with path.open("r", encoding="utf-8") as handle:
                    index = json.load(handle)
            except (OSError, ValueError) as exc:
                raise AssetManifestError(f"asset index unavailable: {path}: {exc}") from exc
            if not isinstance(index, dict) or not index.get("version"):
                raise AssetManifestError(f"invalid asset index: {path}")
            self._index = index
            return index

    def available(self) -> bool:
        try:
            self._load()
            return True
        except AssetManifestError:
            return False

    def closure(self) -> dict | None:
        """Optional B1 closure evidence (map visual status + unsupported classes)."""
        if self._closure is not None:
            return self._closure or None
        path = self._directory / "closure-report.json"
        try:
            with path.open("r", encoding="utf-8") as handle:
                doc = json.load(handle)
        except (OSError, ValueError):
            self._closure = {}
            return None
        self._closure = doc if isinstance(doc, dict) else {}
        return self._closure or None

    def version(self) -> str | None:
        try:
            return str(self._load()["version"])
        except AssetManifestError:
            return None

    def contract(self) -> dict:
        index = self._load()
        return {
            "protocol": int(index.get("protocol") or PROTOCOL),
            "manifest": str(index["version"]),
            "base": asset_base_url(),
            "manifest_url": f"{asset_base_url()}/assets/manifest/manifest-{index['version']}.json",
            "readiness_timeout_ms": int(readiness_timeout() * 1000),
        }

    def warm_ids(self) -> list[str]:
        """Files of every multiplayer map, fetched in the lobby before a room exists."""
        index = self._load()
        maps = index.get("maps") or {}
        groups = [*(index.get("modes") or {}).values(), maps.get("19") or ()]
        return list(dict.fromkeys(asset_id for group in groups for asset_id in group))

    def manifest_payload(self) -> dict:
        """Client-facing manifest (version + content-addressed object map)."""
        index = self._load()
        return {
            "schema": "bb-asset-manifest/v1",
            "public_media": index.get("public_media", {}),
            "large_media": index.get("large_media", []),
            "version": index["version"],
            "protocol": int(index.get("protocol") or PROTOCOL),
            "assets": {
                key: {"u": value["url"], "s": value["sha256"], "b": value["bytes"], "t": value["type"]}
                for key, value in sorted((index.get("assets") or {}).items())
            },
        }

    def object_url(self, asset_id: str) -> str | None:
        index = self._load()
        record = (index.get("assets") or {}).get(str(asset_id))
        if not record:
            return None
        base = asset_base_url()
        path = str(record["url"])
        return f"{base}{path}" if base else path

    def disk_path(self, asset_id: str) -> Path | None:
        """Resolve a content-addressed id to a local file (local dev origin)."""
        asset_id = str(asset_id)
        assets_map = self._load().get("assets") or {}
        record = assets_map.get(asset_id)
        if not record and len(asset_id) == 64:
            # Full SHA-256 (R2 canonical key): index keys are its 16-hex prefix.
            record = assets_map.get(asset_id[:16])
            if record and record.get("sha256") != asset_id:
                record = None
        if not record:
            return None
        url = str(record.get("url") or "").split("?", 1)[0]
        assets = ROOT / "assets"
        if url.startswith("/rez/"):
            target = assets / "rez" / url[len("/rez/"):]
        elif url.startswith("/html5/"):
            target = assets / "html5" / url[len("/html5/"):]
        elif url.startswith("/organized-assets/"):
            target = assets / url[len("/organized-assets/"):]
        elif url.startswith("/entertainment-assets/"):
            target = assets / "entertainment" / url[len("/entertainment-assets/"):]
        else:
            target = assets / "html5" / url.lstrip("/")
        try:
            resolved = target.resolve()
        except OSError:
            return None
        return resolved if resolved.is_file() and resolved.is_relative_to(assets.resolve()) else None

    def verify(self) -> dict:
        """Cheap start-up integrity check: every indexed object file exists."""
        index = self._load()
        missing = []
        for asset_id, record in (index.get("assets") or {}).items():
            if self.disk_path(asset_id) is None:
                missing.append(str(record.get("url")))
                if len(missing) >= 20:
                    break
        return {"version": index.get("version"), "assets": len(index.get("assets") or {}),
                "missing": missing}

    # -- battle requirements -------------------------------------------
    def requirements(self, config: dict, participants: list[dict]) -> dict:
        """Return compact, versioned requirements for one match configuration.

        ``participants`` entries need ``tank_id`` and may carry ``external_id``
        (skins/appearance) plus ``camp``/``object_id`` for the signature.
        """
        index = self._load()
        normalized_set = set()
        for actor in participants or ():
            tank_id = actor.get("tank_id")
            external = actor.get("external_id")
            gear = actor.get("gear")
            tokens = ()
            if isinstance(gear, (list, tuple)):
                tokens = tuple(sorted({str(item) for item in gear
                                       if isinstance(item, (int, str))})[:64])
            normalized_set.add((
                int(tank_id) if isinstance(tank_id, int) else 0,
                int(external) if isinstance(external, int) else 0,
                tokens,
            ))
        normalized = [{"t": tank, "e": external, "g": list(tokens)}
                      for tank, external, tokens in sorted(normalized_set)]
        map_id = int(config.get("map_id") or 0)
        mode = str(config.get("mode_key") or config.get("entertainment_mode") or "")
        signature_doc = {
            "manifest": index["version"],
            "map": map_id,
            "mode": mode,
            "team_size": int(config.get("team_size") or 0),
            "actors": [[item["t"], item["e"], item["g"]] for item in normalized],
        }
        signature = hashlib.sha256(
            json.dumps(signature_doc, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:24]

        with self._lock:
            cached = self._cache.get(signature)
            if cached is not None:
                self._cache.move_to_end(signature)
                self._cache_hits += 1
                return cached

        tanks_table = index.get("tanks") or {}
        groups: dict[str, list[str]] = {"tank": [], "map": [], "mode": []}
        tank_seen: set[str] = set()
        for actor in normalized:
            entry = tanks_table.get(str(actor["t"]))
            if not isinstance(entry, dict):
                continue
            ids = self._actor_ids(entry, actor["e"])
            for asset_id in ids:
                if asset_id not in tank_seen:
                    tank_seen.add(asset_id)
                    groups["tank"].append(asset_id)
        groups["map"] = list((index.get("maps") or {}).get(str(map_id)) or ())
        groups["mode"] = list((index.get("modes") or {}).get(mode) or ())

        meta = (index.get("map_meta") or {}).get(str(map_id)) or {}
        coverage = str(meta.get("coverage") or "unknown")
        closure = self.closure()
        map_closure = ((closure or {}).get("maps") or {}).get(str(map_id)) or {}
        unsupported_names = [item.get("class") for item in (closure or {}).get("unsupported_classes") or ()
                             if isinstance(item, dict) and item.get("class") and item.get("class") != "legacy_swf_provenance"]
        result = {
            "protocol": int(index.get("protocol") or PROTOCOL),
            "manifest": index["version"],
            "config": signature,
            "base": asset_base_url(),
            "count": sum(len(value) for value in groups.values()),
            "map_coverage": coverage,
            "map_complete": coverage in ("native", "catalog", "family"),
            "visual_verified": bool(map_closure.get("visual_verified")),
            "fallback_class": str(map_closure.get("fallback_class") or ""),
            "unsupported": unsupported_names,
            "match": {
                "map": map_id,
                "mode": mode,
                "team_size": int(config.get("team_size") or 0),
                "actors": [{"tank": item["t"], "skin": item["e"], "gear": item["g"]}
                           for item in normalized],
            },
            "groups": groups,
        }
        with self._lock:
            self._resolved += 1
            self._cache[signature] = result
            while len(self._cache) > CACHE_LIMIT:
                self._cache.popitem(last=False)
        return result

    @staticmethod
    def _actor_ids(entry: dict, external: int) -> list[str]:
        skins = entry.get("skins") or {}
        base = entry.get("base") or {}
        key = str(external)
        if key in skins:
            return list(skins[key])
        if key in base:
            return list(base[key])
        default = entry.get("default")
        if default is not None and str(default) in base:
            return list(base[str(default)])
        if base:
            return list(next(iter(base.values())))
        return []

    def stats(self) -> dict:
        with self._lock:
            return {"resolved": self._resolved, "cache_hits": self._cache_hits,
                    "cached": len(self._cache), "available": self._index is not None}


RESOLVER = AssetResolver()
