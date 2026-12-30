"""Focused B1 asset-build tests (R-ASSET-001..004, C-001).

These run on a tiny synthetic tree so they stay fast and hermetic; the real
catalog build is exercised separately by the B1 acceptance commands.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_asset_manifest as bam  # noqa: E402

PNG_BYTES = (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\r" + b"IHDR"
             + (3).to_bytes(4, "big") + (2).to_bytes(4, "big")
             + b"\x08\x06\x00\x00\x00")
MAP_BYTES = PNG_BYTES + b"\x01"
JSON_BYTES = b'{"items":[' + b"1," * 200 + b"1]}"
SWF_BYTES = b"FWS\x0a\x00\x00\x00"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _declared(url: str, data: bytes) -> dict:
    return {"url": url, "sha256": _sha(data), "bytes": len(data)}


def make_fixture(base: Path, *, missing_required: bool = False) -> Path:
    root = base
    assets = root / "assets"
    html5 = assets / "html5"
    html5.mkdir(parents=True, exist_ok=True)

    _write(assets / "rez" / "tank" / "body.png", PNG_BYTES)
    _write(assets / "rez" / "lore" / "readme.json", JSON_BYTES)
    _write(assets / "rez" / "map" / "stage34.jpg", MAP_BYTES)
    _write(assets / "rez" / "logic" / "legacy.swf", SWF_BYTES)

    logicals = ["zh_CN/logic/legacy.swf", "zh_CN/logic/gone.swf",
                "zh_CN/lore/readme.json"]
    declared = {
        "zh_CN/tank/body.png": _declared("/rez/tank/body.png", PNG_BYTES),
        "zh_CN/lore/readme.json": _declared("/rez/lore/readme.json", JSON_BYTES),
        "zh_CN/map/stage34.jpg": _declared("/rez/map/stage34.jpg", MAP_BYTES),
        "zh_CN/logic/legacy.swf": _declared("/rez/logic/legacy.swf", SWF_BYTES),
        "zh_CN/logic/gone.swf": _declared("/rez/logic/gone.swf", b"absent"),
    }
    if missing_required:
        logicals.append("zh_CN/logic/missing.png")
        declared["zh_CN/logic/missing.png"] = _declared("/rez/logic/missing.png", b"absent")

    m6 = {
        "assets": declared,
        "dependencyManifests": {
            "runtime": {},
            "tanks": {
                "1": {
                    "baseByExternal": {
                        "0": {
                            "assetUrls": ["/rez/tank/body.png"],
                            "audioUrls": [],
                            "logicalResources": logicals,
                            "typedIds": {},
                        }
                    }
                }
            },
            "maps": {},
        },
    }
    (html5 / "m6_asset_catalog.json").write_text(json.dumps(m6), encoding="utf-8")
    m810 = {
        "assets": {"zh_CN/map/stage34.jpg": _declared("/rez/map/stage34.jpg", MAP_BYTES)},
        "dependencies": {
            "34": {
                "logicalResources": ["zh_CN/map/stage34.jpg"],
                "typedIds": {"effect": [105]},
                "missing": [{
                    "kind": "effect", "id": 105, "reason": "template_row_missing",
                    "nativeResolution": {"status": "native special case"},
                }],
            }
        },
        "mapChoices": [{"mode": "classic", "mapId": 34}],
    }
    (html5 / "m810_modes_catalog.json").write_text(json.dumps(m810), encoding="utf-8")
    tank_manifest = {"tankId": 1, "appearances": {"default": 0, "skins": [0]}}
    _write(assets / "tanks" / "1" / "manifest.json",
           json.dumps(tank_manifest).encode("utf-8"))
    return root


class AssetBuildTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = make_fixture(self.base)

    def tearDown(self):
        self._tmp.cleanup()

    def _build(self, root=None):
        return bam.AssetIndexBuilder(root or self.root).build()

    def test_manifest_is_deterministic_and_swf_is_provenance(self):
        first = self._build()
        second = self._build()
        self.assertEqual(first["manifest"]["version"], second["manifest"]["version"])
        self.assertEqual(first["manifest"], second["manifest"])
        self.assertEqual(len(first["manifest"]["version"]), 64)
        self.assertEqual(first["report"]["missing_required"], [])
        self.assertEqual(first["report"]["asset_count"], 3)
        prov = first["artifacts"]["closure_report"]["provenance"]
        self.assertEqual(prov["unique_count"], 2)
        self.assertEqual(prov["present_on_disk_count"], 1)
        self.assertEqual(prov["missing_count"], 1)

    def test_ui_media_changes_release_but_not_battle_requirements(self):
        before = self._build()
        image = self.root / "assets/html5/assets_m8/menu/bg.png"
        _write(image, PNG_BYTES + b"background")
        _write(image.with_name("copy.png"), image.read_bytes())
        _write(image.with_name("ignored.js"), b"not public media")
        result = self._build()
        self.assertNotEqual(before["manifest"]["version"], result["manifest"]["version"])
        self.assertEqual(before["manifest"]["assets"], result["manifest"]["assets"])
        media = result["manifest"]["public_media"]
        self.assertEqual(media["/html5/assets_m8/menu/bg.png"], _sha(image.read_bytes()))
        self.assertEqual(media["/html5/assets_m8/menu/copy.png"], _sha(image.read_bytes()))
        self.assertNotIn("/html5/assets_m8/menu/ignored.js", media)
        self.assertEqual(result["manifest"]["large_media"], [])
        _write(image, PNG_BYTES + b"x" * bam.LARGE_BYTES)
        self.assertEqual(self._build()["manifest"]["large_media"], ["/html5/assets_m8/menu/bg.png"])
        _write(image, PNG_BYTES + b"background")
        objects = result["artifacts"]["object_inventory"]["objects"]
        matches = [obj for obj in objects if obj["sha256"] == _sha(image.read_bytes())]
        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0]["object_only"])

    def test_object_inventory_compression_and_decoded_sizes(self):
        result = self._build()
        inv = result["artifacts"]["object_inventory"]
        self.assertEqual(inv["schema"], "bb-asset-object-inventory/v1")
        for entry in inv["objects"]:
            self.assertEqual(entry["object_path"],
                             f"objects/{entry['sha256'][:2]}/{entry['sha256']}")
            self.assertEqual(entry["cache_control"], bam.CACHE_IMMUTABLE)
        json_entries = [e for e in inv["objects"] if e["type"] == "application/json"]
        self.assertTrue(json_entries)
        self.assertEqual(json_entries[0]["content_encoding"], "gzip")
        self.assertLess(json_entries[0]["gzip_bytes"], json_entries[0]["bytes"])
        png_entries = [e for e in inv["objects"] if e["type"] == "image/png"]
        self.assertTrue(all(e["content_encoding"] == "identity" for e in png_entries))
        size = result["artifacts"]["size_report"]
        png = size["by_type"]["image/png"]
        self.assertEqual(png["decoded_estimate_bytes"], 3 * 2 * 4 * len(png_entries))

    def test_ownership_closure_and_unsupported_classes(self):
        result = self._build()
        classification = result["classification"]
        self.assertEqual(classification["assets_with_owner"], classification["assets_total"])
        self.assertEqual(classification["unclassified"], [])
        closure = result["artifacts"]["closure_report"]
        self.assertEqual(closure["maps"]["34"]["fallback_class"], "canonical")
        self.assertEqual(closure["runtime"]["effect"]["keys_unresolved"], 1)
        classes = {item["class"] for item in closure["unsupported_classes"]}
        self.assertIn("legacy_swf_provenance", classes)
        self.assertIn("unmapped_runtime_kind", classes)
        self.assertIn("documented_template_row_missing", classes)

    def test_missing_non_swf_logical_is_required(self):
        root = make_fixture(self.base / "req", missing_required=True)
        result = self._build(root)
        urls = {item["url"] for item in result["report"]["missing_required"]}
        self.assertIn("/rez/logic/missing.png", urls)

    def test_check_writes_nothing_and_verify_objects(self):
        out = self.base / "out"
        rc = bam.main(["--root", str(self.root), "--out", str(out), "--check"])
        self.assertEqual(rc, 0)
        self.assertFalse(out.exists())

        rc = bam.main(["--root", str(self.root), "--out", str(out)])
        self.assertEqual(rc, 0)
        self.assertTrue((out / "object-inventory.json").is_file())
        self.assertTrue((out / "size-report.json").is_file())
        self.assertTrue((out / "closure-report.json").is_file())

        rc = bam.main(["--root", str(self.root), "--out", str(out), "--check",
                       "--verify-objects"])
        self.assertEqual(rc, 0)

        builder = bam.AssetIndexBuilder(self.root)
        result = builder.build()
        clean = builder.verify_objects(result)
        self.assertEqual(clean["missing_count"], 0)
        self.assertEqual(clean["size_mismatch_count"], 0)

        (self.root / "assets" / "rez" / "map" / "stage34.jpg").unlink()
        broken = builder.verify_objects(result)
        self.assertGreaterEqual(broken["missing_count"], 1)


if __name__ == "__main__":
    unittest.main()

