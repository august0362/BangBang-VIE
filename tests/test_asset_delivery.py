"""Focused B4 static-delivery tests (R-CDN-001..003, C-005).

Hermetic: a tiny synthetic inventory and an in-memory fake S3 transport. The
real catalog is exercised by the B4 acceptance commands in the handoff.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import deploy_assets_r2 as dep  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40 + b"ent"
JPG = b"\xff\xd8\xff\xe0" + b"jpeg" * 30
JSON = b'{"k":[' + b"1," * 400 + b"1]}"
CACHE_IMM = dep.CACHE_IMMUTABLE
CACHE_LEG = dep.CACHE_LEGACY
CACHE_LAT = dep.CACHE_LATEST


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _entry(url: str, data: bytes, mime: str, encoding: str = "identity") -> dict:
    sha = _sha(data)
    entry = {
        "asset_id": sha[:16], "bytes": len(data), "cache_control": CACHE_IMM,
        "content_encoding": encoding, "object_path": dep.object_key(sha),
        "sha256": sha, "type": mime, "url": url,
    }
    if encoding == "gzip":
        entry["gzip_bytes"] = len(gzip.compress(data, dep.GZIP_LEVEL))
    return entry


class FakeS3:
    """Minimal aws CLI stand-in for cp/head-object, with header fidelity."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.store: dict[str, dict] = {}
        self.fail_keys: set[str] = set()

    def put(self, entry: dict, key: str, cache: str) -> None:
        expected = dep._head_expected(entry, cache)
        self.store[key] = expected

    def _key_from_cp(self, args: list[str]) -> str:
        dest = next(a for a in args if a.startswith("s3://"))
        return dest.split("/", 3)[3]

    def __call__(self, args):
        self.calls.append(list(args))
        if "cp" in args:
            key = self._key_from_cp(args)
            if key in self.fail_keys:
                return False, "", "simulated upload failure"
            cache = args[args.index("--cache-control") + 1]
            meta = args[args.index("--metadata") + 1]
            fields = dict(part.split("=", 1) for part in meta.split(","))
            # Reconstruct the transferred length from the actual temp file.
            source = Path(args[args.index("s3") + 2])
            head = {
                "ContentLength": source.stat().st_size,
                "ContentType": args[args.index("--content-type") + 1],
                "CacheControl": cache,
                "Metadata": {"sha256": fields["sha256"]},
            }
            if "--content-encoding" in args:
                head["ContentEncoding"] = args[args.index("--content-encoding") + 1]
            self.store[key] = head
            return True, "", ""
        if "head-object" in args:
            key = args[args.index("--key") + 1]
            if key not in self.store:
                return False, "", "404 Not Found"
            return True, json.dumps(self.store[key]), ""
        return True, "", ""


def build_fixture(root: Path) -> dict:
    assets = root / "assets"
    (assets / "rez" / "map").mkdir(parents=True)
    (assets / "html5" / "assets_m8").mkdir(parents=True)
    (assets / "entertainment" / "scene").mkdir(parents=True)
    (assets / "rez" / "map" / "a.jpg").write_bytes(JPG)
    (assets / "html5" / "assets_m8" / "b.json").write_bytes(JSON)
    (assets / "entertainment" / "scene" / "c.png").write_bytes(PNG)

    objs = [
        _entry("/rez/map/a.jpg", JPG, "image/jpeg"),
        _entry("/html5/assets_m8/b.json", JSON, "application/json", "gzip"),
        _entry("/entertainment-assets/scene/c.png", PNG, "image/png"),
    ]
    version = "a" * 64
    manifest = {
        "schema": "bb-asset-manifest/v1", "protocol": 1, "version": version,
        "assets": {o["asset_id"]: {"b": o["bytes"], "s": o["sha256"],
                                   "t": o["type"], "u": o["url"]} for o in objs},
    }
    inv = {
        "schema": dep.INVENTORY_SCHEMA, "cache_control": CACHE_IMM,
        "object_path_template": "objects/{sha256[0:2]}/{sha256}",
        "objects": objs,
        "totals": {"objects": len(objs),
                   "raw_bytes": sum(o["bytes"] for o in objs)},
    }
    mdir = root / "manifest"
    mdir.mkdir()
    (mdir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (mdir / f"manifest-{version}.json").write_text(json.dumps(manifest),
                                                   encoding="utf-8")
    (mdir / "object-inventory.json").write_text(json.dumps(inv), encoding="utf-8")
    (mdir / f"index-{version}.json").write_text(json.dumps({"version": version}),
                                                encoding="utf-8")
    return {"manifest_dir": mdir, "objects": objs, "version": version,
            "manifest": manifest}


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fx = build_fixture(self.root)
        self.state = self.fx["manifest_dir"] / "r2-state.json"
        self._old_assets = dep.ASSETS
        dep.ASSETS = self.root / "assets"

    def tearDown(self):
        dep.ASSETS = self._old_assets
        self.tmp.cleanup()

    def _apply(self, fake, **kw):
        return dep.deploy(
            manifest_dir=self.fx["manifest_dir"], bucket="bucket",
            endpoint="https://r2.example", apply=True,
            aliases=kw.pop("aliases", True), workers=1,
            state_path=self.state, verify_hashes=False,
            runner=fake, out=lambda *_: None, **kw)

    def test_resolve_source_covers_inventory_trees(self):
        for entry in self.fx["objects"]:
            path = dep.resolve_source(entry["url"])
            self.assertIsNotNone(path, entry["url"])
            self.assertTrue(path.is_file(), entry["url"])
        self.assertIsNone(dep.resolve_source("/unknown/x.png"))

    def test_public_media_only_needs_one_immutable_object_per_hash(self):
        objects = [dict(entry, object_only=True) for entry in self.fx["objects"]]
        result = dep.plan(objects, {}, aliases=True)
        self.assertEqual(len(result["pending"]), len(objects))
        self.assertEqual(result["pending_aliases"], [])

    def test_verify_local_detects_corruption(self):
        entry = self.fx["objects"][0]
        self.assertEqual(dep.verify_local(entry), [])
        (self.root / "assets" / "rez" / "map" / "a.jpg").write_bytes(JPG + b"x")
        self.assertTrue(any(p.startswith("size_mismatch")
                            for p in dep.verify_local(entry)))

    def test_gzip_payload_is_deterministic(self):
        entry = next(e for e in self.fx["objects"]
                     if e["content_encoding"] == "gzip")
        with tempfile.TemporaryDirectory() as td:
            payload = dep._prepare_payload(entry, Path(td))
            self.assertEqual(payload.stat().st_size, entry["gzip_bytes"])
            self.assertEqual(gzip.decompress(payload.read_bytes()),
                             (self.root / "assets" / "html5" / "assets_m8"
                              / "b.json").read_bytes())

    def test_dry_run_without_cloud_config_does_not_upload(self):
        fake = FakeS3()
        result = dep.deploy(
            manifest_dir=self.fx["manifest_dir"], bucket="", endpoint="",
            apply=False, aliases=True, workers=1, state_path=self.state,
            verify_hashes=False, runner=fake, out=lambda *_: None)
        self.assertEqual(result["status"], "DRY_RUN_NO_CLOUD_CONFIG")
        self.assertEqual(fake.calls, [])

    def test_upload_order_is_objects_then_manifest_then_latest(self):
        fake = FakeS3()
        result = self._apply(fake)
        self.assertEqual(result["status"], "APPLIED")
        cp_keys = [self._cp_key(c) for c in fake.calls if "cp" in c]
        manifest_keys = [k for k in cp_keys if "manifest" in k]
        object_keys = [k for k in cp_keys if "manifest" not in k]
        self.assertEqual(len(object_keys), 3 + 3)  # canonical + legacy aliases
        self.assertEqual(cp_keys[-1], "assets/manifest.json")
        self.assertIn(f"assets/manifest/manifest-{self.fx['version']}.json",
                      manifest_keys)
        first_manifest = cp_keys.index(
            f"assets/manifest/manifest-{self.fx['version']}.json")
        self.assertTrue(all(cp_keys.index(k) < first_manifest
                            for k in object_keys))
        state = json.loads(self.state.read_text())
        self.assertEqual(state["active"], self.fx["version"])
        self.assertEqual(len(state["objects"]), 3)
        self.assertEqual(len(state["aliases"]), 3)

    def test_incremental_second_run_uploads_nothing(self):
        fake = FakeS3()
        self._apply(fake)
        fake.calls.clear()
        second = self._apply(fake)
        self.assertEqual(second["objects_new"], 0)
        cp_keys = [self._cp_key(c) for c in fake.calls if "cp" in c]
        self.assertEqual(cp_keys, ["assets/manifest.json"])

    def test_changed_file_with_same_url_is_uploaded_again(self):
        fake = FakeS3()
        self._apply(fake)
        fake.calls.clear()
        new = JPG + b"v2"
        (self.root / "assets" / "rez" / "map" / "a.jpg").write_bytes(new)
        inv_path = self.fx["manifest_dir"] / "object-inventory.json"
        inv = json.loads(inv_path.read_text(encoding="utf-8"))
        inv["objects"][0] = _entry("/rez/map/a.jpg", new, "image/jpeg")
        inv_path.write_text(json.dumps(inv), encoding="utf-8")
        self._apply(fake)
        self.assertIn("rez/map/a.jpg",
                      [self._cp_key(c) for c in fake.calls if "cp" in c])

    def test_v1_state_is_treated_as_incremental(self):
        first = self.fx["objects"][0]
        self.state.write_text(json.dumps({
            "schema": "bb-r2-state/v1",
            "objects": {first["object_path"]: 123},
            "releases": [], "active": None}), encoding="utf-8")
        objects = dep.load_inventory(self.fx["manifest_dir"])
        summary = dep.plan(objects, dep.load_state(self.state), aliases=False)
        self.assertEqual(summary["objects_new"], 2)
        self.assertNotIn(first, summary["pending"])

    def test_interrupted_upload_never_publishes_manifest(self):
        fake = FakeS3()
        fake.fail_keys.add(dep.object_key(self.fx["objects"][0]["sha256"]))
        with self.assertRaises(dep.DeliveryError):
            self._apply(fake)
        cp_keys = [self._cp_key(c) for c in fake.calls if "cp" in c]
        self.assertFalse([k for k in cp_keys if "manifest" in k])
        state = json.loads(self.state.read_text()) if self.state.exists() else {}
        self.assertIn(state.get("active"), (None,))

    def test_rollback_blocks_when_objects_missing(self):
        fake = FakeS3()
        with self.assertRaises(dep.DeliveryError):
            dep.rollback(manifest_dir=self.fx["manifest_dir"], bucket="bucket",
                         endpoint="https://r2.example", version=self.fx["version"],
                         apply=True, state_path=self.state, runner=fake,
                         out=lambda *_: None)

    def test_rollback_repoints_latest_after_verifying_objects(self):
        fake = FakeS3()
        for entry, key in self._expected_keys():
            fake.put(entry, key, CACHE_IMM)
        result = dep.rollback(
            manifest_dir=self.fx["manifest_dir"], bucket="bucket",
            endpoint="https://r2.example", version=self.fx["version"],
            apply=True, state_path=self.state, runner=fake,
            out=lambda *_: None)
        self.assertEqual(result["status"], "ROLLED_BACK")
        cp_keys = [self._cp_key(c) for c in fake.calls if "cp" in c]
        self.assertEqual(cp_keys[-1], "assets/manifest.json")
        self.assertEqual(json.loads(self.state.read_text())["active"],
                         self.fx["version"])

    def _expected_keys(self):
        for entry in self.fx["objects"]:
            yield entry, entry["object_path"]

    def _cp_key(self, args):
        return next(a for a in args if a.startswith("s3://")).split("/", 3)[3]


class NginxPolicyTests(unittest.TestCase):
    def _read(self, name):
        return (ROOT / "deployment" / "nginx" / name).read_text(encoding="utf-8")

    def _block(self, conf, start):
        i = conf.index(start)
        nxt = conf.find("\nlocation ", i + 1)
        return conf[i:] if nxt < 0 else conf[i:nxt]

    def test_entertainment_assets_route_present(self):
        self.assertIn("location ^~ /bangbang-vie/entertainment-assets/",
                      self._read("bangbang-vie.conf"))

    def test_legacy_paths_use_conditional_cache(self):
        conf = self._read("bangbang-vie.conf")
        for start in ("location ^~ /bangbang-vie/rez/",
                      "location ^~ /bangbang-vie/html5/assets",
                      "location ^~ /bangbang-vie/entertainment-assets/"):
            block = self._block(conf, start)
            self.assertIn("add_header Cache-Control $bb_vie_asset_cache always;",
                          block, start)
            self.assertNotIn("max-age=31536000, immutable", block, start)
        self.assertIn("bb_vie_asset_cache", self._read("bangbang-vie-limits.conf"))

    def test_content_addressed_objects_and_versioned_manifest_immutable(self):
        conf = self._read("bangbang-vie.conf")
        for start in ("location ^~ /bangbang-vie/assets/objects/",
                      "location ^~ /bangbang-vie/assets/manifest/"):
            block = self._block(conf, start)
            self.assertIn("max-age=31536000, immutable", block, start)

    def test_manifest_pointer_is_mutable(self):
        conf = self._read("bangbang-vie.conf")
        block = self._block(conf, "location = /bangbang-vie/assets/manifest.json")
        self.assertIn("max-age=60, must-revalidate", block)
        self.assertNotIn("max-age=31536000", block)

    def test_gameplay_catch_all_is_plain_prefix(self):
        conf = self._read("bangbang-vie.conf")
        self.assertIn("\nlocation /bangbang-vie/ {", conf)
        self.assertNotIn("\nlocation ^~ /bangbang-vie/ {", conf)

    def test_asset_traffic_is_outside_gameplay_limits(self):
        conf = self._read("bangbang-vie.conf")
        for start in ("location ^~ /bangbang-vie/assets/objects/",
                      "location ^~ /bangbang-vie/rez/",
                      "location ^~ /bangbang-vie/html5/assets",
                      "location ^~ /bangbang-vie/entertainment-assets/"):
            block = self._block(conf, start)
            self.assertNotIn("limit_req", block, start)
            self.assertNotIn("limit_conn", block, start)
        generic = self._block(conf, "\nlocation /bangbang-vie/ {")
        self.assertIn("limit_req", generic)


if __name__ == "__main__":
    unittest.main()

