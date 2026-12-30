#!/usr/bin/env python3
"""Incrementally deploy Bang Bang content-addressed assets to Cloudflare R2.

This is the B4 static-delivery deployer. It consumes the authoritative
``object-inventory.json`` produced by B1 (``tools/build_asset_manifest.py``)
instead of reconstructing object paths from the manifest:

* object key, SHA-256, byte size, MIME type and Content-Encoding come from
  the inventory record;
* the local source file is resolved from the inventory ``url`` (including the
  ``/entertainment-assets/`` tree);
* every payload is re-hashed locally before upload;
* every uploaded object is verified with HEAD (length, MIME, encoding, cache
  policy and SHA-256 metadata) before the manifest is published;
* the versioned manifest is uploaded after all objects verify, and the mutable
  ``assets/manifest.json`` pointer is published last;
* previous releases and immutable objects are retained, so rollback only
  repoints the latest pointer.

Public URL mapping (shared client contract C-001/C-002/C-005):

* canonical immutable objects -> ``objects/<sha[0:2]>/<sha>`` (C-001)
* versioned manifest          -> ``assets/manifest/manifest-<version>.json``
* mutable pointer             -> ``assets/manifest.json``
* optional legacy aliases     -> the exact client URL path (``html5/...``,
  ``rez/...``, ``entertainment-assets/...``) so ``<base><u>`` resolves on the
  R2 custom domain. Legacy aliases carry a mutable cache policy; only the
  content-addressed canonical keys and versioned manifests are immutable.

Safety:
* dry-run by default; ``--apply`` is required to touch R2
* credentials come only from the environment/aws profile and are never printed
* unchanged objects are never re-uploaded (state file, atomic writes)
* interrupted runs never publish a manifest: the pointer is only repointed
  after every referenced object HEAD-verifies
* no object is ever deleted; rollback repoints ``assets/manifest.json``

Requires AWS CLI v2 (``aws``) for ``--apply``/``--verify``. All planning,
integrity checks and dry-runs work without the AWS CLI or credentials.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
MANIFEST_DIR_DEFAULT = ROOT / "runtime" / "asset-manifest"
INVENTORY_SCHEMA = "bb-asset-object-inventory/v1"
STATE_SCHEMA = "bb-r2-state/v2"
CACHE_IMMUTABLE = "public, max-age=31536000, immutable"
CACHE_LEGACY = "public, max-age=300, must-revalidate"
CACHE_LATEST = "public, max-age=60, must-revalidate"
GZIP_LEVEL = 6
ALLOWED_TYPES = {
    "image/png", "image/jpeg", "image/webp", "audio/mpeg", "audio/wav", "audio/ogg",
    "application/json", "application/octet-stream",
}
ALLOWED_ENCODINGS = {"identity", "gzip"}
PUBLIC_PREFIXES = ("/html5/", "/rez/", "/entertainment-assets/",
                   "/organized-assets/")


class DeliveryError(RuntimeError):
    """Raised for configuration or integrity problems that abort a run."""


def resolve_source(url: str) -> Path | None:
    """Map an inventory URL to its source file under ``assets/``.

    This is the B4 fix for the previously missing ``/entertainment-assets/``
    mapping: the URL tree maps to ``assets/entertainment/``.
    """
    clean = urlsplit(url).path
    if clean.startswith("/rez/"):
        return ASSETS / "rez" / clean[len("/rez/"):]
    if clean.startswith("/html5/"):
        return ASSETS / "html5" / clean[len("/html5/"):]
    if clean.startswith("/entertainment-assets/"):
        return ASSETS / "entertainment" / clean[len("/entertainment-assets/"):]
    if clean.startswith("/organized-assets/"):
        return ASSETS / clean[len("/organized-assets/"):]
    return None


def object_key(sha: str) -> str:
    return f"objects/{sha[:2]}/{sha}"


def public_alias_key(url: str) -> str | None:
    clean = urlsplit(url).path
    return clean.lstrip("/") if clean.startswith(PUBLIC_PREFIXES) else None


def load_inventory(manifest_dir: Path) -> list[dict]:
    path = manifest_dir / "object-inventory.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DeliveryError(f"object_inventory_unreadable: {exc}") from exc
    if data.get("schema") != INVENTORY_SCHEMA:
        raise DeliveryError(f"object_inventory_schema: {data.get('schema')!r}")
    objects = data.get("objects")
    if not isinstance(objects, list) or not objects:
        raise DeliveryError("object_inventory_empty")
    seen: set[str] = set()
    for entry in objects:
        sha = str(entry.get("sha256") or "")
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise DeliveryError(f"object_inventory_bad_sha: {sha!r}")
        if sha in seen:
            raise DeliveryError(f"object_inventory_duplicate_sha: {sha}")
        seen.add(sha)
        if entry.get("object_path") != object_key(sha):
            raise DeliveryError(f"object_inventory_bad_path: {entry.get('url')!r}")
        if entry.get("content_encoding") not in ALLOWED_ENCODINGS:
            raise DeliveryError(f"object_inventory_bad_encoding: {entry.get('url')!r}")
        if entry.get("type") not in ALLOWED_TYPES:
            raise DeliveryError(f"object_inventory_bad_mime: {entry.get('url')!r}")
    return objects


def load_manifest(manifest_dir: Path) -> dict:
    try:
        return json.loads((manifest_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DeliveryError(f"manifest_unreadable: {exc}") from exc


def verify_local(entry: dict, *, hash_bytes: bool = True) -> list[str]:
    """Return integrity problems for one inventory entry (empty when valid)."""
    problems: list[str] = []
    url = str(entry.get("url") or "")
    source = resolve_source(url)
    if source is None or not source.is_file():
        return [f"missing_source: {url}"]
    try:
        data = source.read_bytes()
    except OSError as exc:
        return [f"unreadable_source: {url}: {exc}"]
    if len(data) != int(entry.get("bytes", -1)):
        problems.append(f"size_mismatch: {url} disk={len(data)} inv={entry.get('bytes')}")
    if hash_bytes:
        sha = hashlib.sha256(data).hexdigest()
        if sha != entry.get("sha256"):
            problems.append(f"sha256_mismatch: {url}")
    encoding = entry.get("content_encoding")
    if encoding == "gzip":
        compressed = gzip.compress(data, GZIP_LEVEL)
        if len(compressed) != int(entry.get("gzip_bytes", -1)):
            problems.append(
                f"gzip_bytes_mismatch: {url} computed={len(compressed)} "
                f"inv={entry.get('gzip_bytes')}")
        if len(compressed) >= len(data):
            problems.append(f"gzip_not_smaller: {url}")
    elif encoding == "identity" and int(entry.get("bytes", 0)) <= 0:
        problems.append(f"empty_identity: {url}")
    return problems


def transmitted_length(entry: dict) -> int:
    if entry.get("content_encoding") == "gzip":
        return int(entry["gzip_bytes"])
    return int(entry["bytes"])


def load_state(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": STATE_SCHEMA, "objects": {}, "aliases": {},
                "releases": [], "active": None, "manifests": {}}
    if raw.get("schema") == "bb-r2-state/v1":
        migrated = {}
        for key, uploaded in (raw.get("objects") or {}).items():
            migrated[key] = {"uploaded_ms": int(uploaded)}
        return {"schema": STATE_SCHEMA, "objects": migrated, "aliases": {},
                "releases": raw.get("releases") or [],
                "active": raw.get("active"), "manifests": {}}
    raw.setdefault("objects", {})
    raw.setdefault("aliases", {})
    raw.setdefault("releases", [])
    raw.setdefault("active", None)
    raw.setdefault("manifests", {})
    return raw


def write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def plan(objects: list[dict], state: dict, *, aliases: bool) -> dict:
    done = state.get("objects") or {}
    done_aliases = state.get("aliases") or {}
    pending = [e for e in objects if e["object_path"] not in done]
    # UI media are read by immutable object key. Legacy battle URLs still need aliases.
    alias_map = {e["sha256"]: None if e.get("object_only") else public_alias_key(e["url"])
                 for e in objects}
    pending_aliases = []
    if aliases:
        pending_aliases = [e for e in objects
                           if alias_map[e["sha256"]]
                           and (done_aliases.get(alias_map[e["sha256"]]) or {}).get(
                               "sha256") != e["sha256"]]
    raw_bytes = sum(int(e["bytes"]) for e in pending)
    transfer = sum(transmitted_length(e) for e in pending)
    alias_bytes = sum(int(e["bytes"]) for e in pending_aliases)
    return {
        "objects_total": len(objects),
        "objects_present": len(objects) - len(pending),
        "objects_new": len(pending),
        "objects_new_raw_bytes": raw_bytes,
        "objects_new_transfer_bytes": transfer,
        "aliases_requested": bool(aliases),
        "aliases_new": len(pending_aliases),
        "aliases_new_raw_bytes": alias_bytes,
        "pending": pending,
        "pending_aliases": pending_aliases,
        "alias_map": alias_map,
    }


def _run(args: list[str], runner) -> tuple[bool, str, str]:
    if runner is not None:
        return runner(list(args))
    proc = subprocess.run(["aws", *args], capture_output=True, text=True)
    return proc.returncode == 0, proc.stdout, proc.stderr


def _aws_base(endpoint: str) -> list[str]:
    return ["--endpoint-url", endpoint]


def upload_args(*, bucket: str, endpoint: str, key: str, source: Path,
                entry: dict, cache: str) -> list[str]:
    args = _aws_base(endpoint) + [
        "s3", "cp", str(source), f"s3://{bucket}/{key}",
        "--content-type", entry["type"],
        "--cache-control", cache,
        "--metadata",
        f"sha256={entry['sha256']},raw-bytes={entry['bytes']},"
        f"content-encoding={entry['content_encoding']}",
        "--only-show-errors",
    ]
    if entry.get("content_encoding") == "gzip":
        args.extend(["--content-encoding", "gzip"])
    return args


def head_args(*, bucket: str, endpoint: str, key: str) -> list[str]:
    return _aws_base(endpoint) + [
        "s3api", "head-object", "--bucket", bucket, "--key", key,
        "--output", "json",
    ]


def _head_expected(entry: dict, cache: str) -> dict:
    expected = {
        "ContentLength": transmitted_length(entry),
        "ContentType": entry["type"],
        "CacheControl": cache,
        "Metadata": {"sha256": entry["sha256"]},
    }
    encoding = entry.get("content_encoding")
    if encoding == "gzip":
        expected["ContentEncoding"] = "gzip"
    return expected


def head_exists(key: str, *, bucket: str, endpoint: str, dry: bool,
                runner) -> list[str]:
    """Existence-only HEAD used by rollback (old releases lack new metadata)."""
    if dry:
        return []
    ok, _out, err = _run(head_args(bucket=bucket, endpoint=endpoint, key=key), runner)
    return [] if ok else [f"missing_object: {key}: {err.strip()[:120]}"]


def check_head(entry: dict, key: str, *, bucket: str, endpoint: str,
               cache: str, dry: bool, runner) -> list[str]:
    if dry:
        return []
    expected = _head_expected(entry, cache)
    ok, out, err = _run(head_args(bucket=bucket, endpoint=endpoint, key=key), runner)
    if not ok:
        return [f"head_failed: {key}: {err.strip()[:160]}"]
    try:
        actual = json.loads(out)
    except ValueError:
        return [f"head_unparsable: {key}"]
    problems: list[str] = []
    for field in ("ContentLength", "ContentType", "ContentEncoding",
                  "CacheControl"):
        if field in expected and actual.get(field) != expected[field]:
            problems.append(f"header_mismatch: {key} {field} "
                            f"got={actual.get(field)!r} want={expected[field]!r}")
    metadata = actual.get("Metadata") or {}
    if expected["Metadata"]["sha256"] != metadata.get("sha256"):
        problems.append(f"sha256_metadata_mismatch: {key}")
    return problems


def _prepare_payload(entry: dict, tmpdir: Path) -> Path:
    source = resolve_source(entry["url"])
    if source is None or not source.is_file():
        raise DeliveryError(f"missing_source: {entry['url']}")
    if entry.get("content_encoding") != "gzip":
        return source
    data = source.read_bytes()
    compressed = gzip.compress(data, GZIP_LEVEL)
    if len(compressed) != int(entry["gzip_bytes"]):
        raise DeliveryError(f"gzip_bytes_mismatch: {entry['url']}")
    target = tmpdir / (entry["sha256"] + ".gz")
    target.write_bytes(compressed)
    return target


def _upload_many(items, *, bucket, endpoint, cache, dry, runner, workers,
                 tmpdir, cache_for) -> tuple[list[str], list[str]]:
    """Upload entries; return (uploaded_keys, problems)."""
    uploaded: list[str] = []
    problems: list[str] = []
    if not items:
        return uploaded, problems

    def work(entry):
        key = cache_for(entry)
        payload = _prepare_payload(entry, tmpdir)
        args = upload_args(bucket=bucket, endpoint=endpoint, key=key,
                           source=payload, entry=entry, cache=cache)
        if dry:
            return key, True, ""
        ok, _out, err = _run(args, runner)
        return key, ok, err

    if dry or workers <= 1:
        for entry in items:
            key, ok, err = work(entry)
            if ok:
                uploaded.append(key)
            else:
                problems.append(f"upload_failed: {key}: {str(err).strip()[:160]}")
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(work, e): e for e in items}
            for future in as_completed(futures):
                key, ok, err = future.result()
                if ok:
                    uploaded.append(key)
                else:
                    problems.append(f"upload_failed: {key}: {str(err).strip()[:160]}")
    return uploaded, problems


def run_check_integrity(objects: list[dict], *, hash_bytes: bool,
                        limit: int = 25) -> list[str]:
    problems: list[str] = []
    for entry in objects:
        found = verify_local(entry, hash_bytes=hash_bytes)
        problems.extend(found)
        if len(problems) >= limit:
            break
    return problems


def deploy(*, manifest_dir: Path, bucket: str, endpoint: str, apply: bool,
           aliases: bool, workers: int, state_path: Path,
           verify_hashes: bool, runner=None, out=print) -> dict:
    objects = load_inventory(manifest_dir)
    manifest = load_manifest(manifest_dir)
    version = str(manifest.get("version") or "")
    if len(version) != 64:
        raise DeliveryError(f"manifest_version_invalid: {version!r}")
    state = load_state(state_path)
    summary = plan(objects, state, aliases=aliases)

    # Integrity gate: hash every new object, and every object when asked.
    to_check = summary["pending"] if not verify_hashes else objects
    problems = run_check_integrity(to_check, hash_bytes=True)
    if problems:
        raise DeliveryError("local_integrity_failed: " + "; ".join(problems[:5]))

    result = {
        "version": version,
        "dry_run": not apply,
        "objects_total": summary["objects_total"],
        "objects_present": summary["objects_present"],
        "objects_new": summary["objects_new"],
        "objects_new_transfer_bytes": summary["objects_new_transfer_bytes"],
        "aliases_new": summary["aliases_new"],
        "manifest_key": f"assets/manifest/manifest-{version}.json",
        "latest_key": "assets/manifest.json",
    }
    if not bucket or not endpoint:
        result.update({
            "ok": True,
            "status": "DRY_RUN_NO_CLOUD_CONFIG",
            "objects_uploaded": 0,
            "note": ("No assets were uploaded. Set BB_R2_BUCKET and "
                     "BB_R2_ENDPOINT and re-run with --apply."),
            "required_env": ["BB_R2_BUCKET", "BB_R2_ENDPOINT",
                             "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        })
        out(json.dumps(result, ensure_ascii=False))
        return result

    if apply and runner is None and shutil.which("aws") is None:
        raise DeliveryError("aws_cli_not_found: install AWS CLI v2 to --apply")

    with tempfile.TemporaryDirectory(prefix="bb-r2-") as tmp:
        tmpdir = Path(tmp)
        uploaded, upload_problems = _upload_many(
            summary["pending"], bucket=bucket, endpoint=endpoint,
            cache=CACHE_IMMUTABLE, dry=not apply, runner=runner,
            workers=workers, tmpdir=tmpdir,
            cache_for=lambda e: e["object_path"])
        if upload_problems:
            raise DeliveryError("object_upload_failed: " + "; ".join(upload_problems[:5]))

        alias_uploaded, alias_problems = _upload_many(
            summary["pending_aliases"], bucket=bucket, endpoint=endpoint,
            cache=CACHE_LEGACY, dry=not apply, runner=runner,
            workers=workers, tmpdir=tmpdir,
            cache_for=lambda e: summary["alias_map"][e["sha256"]])
        if alias_problems:
            raise DeliveryError("alias_upload_failed: " + "; ".join(alias_problems[:5]))

        # Verify every canonical object and alias before publishing anything.
        checks = []
        for entry in objects:
            checks.append((entry, entry["object_path"], CACHE_IMMUTABLE))
            alias = summary["alias_map"][entry["sha256"]]
            if alias:
                checks.append((entry, alias, CACHE_LEGACY))

        def verify(item):
            entry, key, cache = item
            return check_head(entry, key, bucket=bucket, endpoint=endpoint,
                              cache=cache, dry=not apply, runner=runner)

        verify_problems: list[str] = []
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for problems in pool.map(verify, checks):
                verify_problems.extend(problems)
        if verify_problems:
            raise DeliveryError("object_verify_failed: " + "; ".join(verify_problems[:5]))

        # Persist object upload state before the manifest so an interrupted
        # manifest publish retries cheaply but never advances the release.
        now_ms = int(time.time() * 1000)
        if apply:
            for entry in summary["pending"]:
                state["objects"][entry["object_path"]] = {
                    "uploaded_ms": now_ms, "sha256": entry["sha256"],
                    "bytes": entry["bytes"], "type": entry["type"],
                    "content_encoding": entry["content_encoding"],
                }
            for entry in summary["pending_aliases"]:
                alias = summary["alias_map"][entry["sha256"]]
                state["aliases"][alias] = {
                    "uploaded_ms": now_ms, "sha256": entry["sha256"],
                }
            write_state(state_path, state)

        versioned = manifest_dir / f"manifest-{version}.json"
        if not versioned.is_file():
            raise DeliveryError(f"versioned_manifest_missing: {versioned.name}")
        versioned_bytes = versioned.read_bytes()
        manifest_entry = {
            "sha256": hashlib.sha256(versioned_bytes).hexdigest(),
            "bytes": len(versioned_bytes),
            "type": "application/json",
            "content_encoding": "identity",
        }
        versioned_key = f"assets/manifest/manifest-{version}.json"
        tmp_manifest = tmpdir / "manifest-versioned.json"
        tmp_manifest.write_bytes(versioned_bytes)
        already = ((state.get("manifests") or {}).get(version) or {}).get(
            "sha256") == manifest_entry["sha256"]
        ok = True
        err = ""
        if apply and not already:
            ok, _out, err = _run(upload_args(
                bucket=bucket, endpoint=endpoint, key=versioned_key,
                source=tmp_manifest, entry=manifest_entry, cache=CACHE_IMMUTABLE),
                runner)
        if not ok:
            raise DeliveryError(f"manifest_upload_failed: {err.strip()[:160]}")
        problems = check_head(manifest_entry, versioned_key, bucket=bucket,
                              endpoint=endpoint, cache=CACHE_IMMUTABLE,
                              dry=not apply, runner=runner)
        if problems:
            raise DeliveryError("manifest_verify_failed: " + "; ".join(problems[:3]))

        # Mutable pointer published last.
        ok, _out, err = _run(upload_args(
            bucket=bucket, endpoint=endpoint, key="assets/manifest.json",
            source=tmp_manifest, entry=manifest_entry, cache=CACHE_LATEST),
            runner) if apply else (True, "", "")
        if not ok:
            raise DeliveryError(f"latest_upload_failed: {err.strip()[:160]}")
        problems = check_head(manifest_entry, "assets/manifest.json",
                              bucket=bucket, endpoint=endpoint,
                              cache=CACHE_LATEST, dry=not apply, runner=runner)
        if problems:
            raise DeliveryError("latest_verify_failed: " + "; ".join(problems[:3]))

    if apply:
        releases = [r for r in state.get("releases", []) if r.get("version") != version]
        releases.append({"version": version, "published_ms": now_ms,
                         "object_count": len(objects)})
        state["releases"] = releases[-32:]
        state.setdefault("manifests", {})[version] = {
            "sha256": manifest_entry["sha256"],
            "bytes": manifest_entry["bytes"],
            "published_ms": now_ms,
        }
        state["active"] = version
        write_state(state_path, state)

    result.update({
        "ok": True,
        "status": "APPLIED" if apply else "DRY_RUN",
        "objects_uploaded": len(uploaded) if apply else 0,
        "aliases_uploaded": len(alias_uploaded) if apply else 0,
        "active": state.get("active"),
    })
    out(json.dumps(result, ensure_ascii=False))
    return result


def rollback(*, manifest_dir: Path, bucket: str, endpoint: str, version: str,
             apply: bool, state_path: Path, runner=None, out=print) -> dict:
    versioned = manifest_dir / f"manifest-{version}.json"
    if not versioned.is_file():
        raise DeliveryError(f"unknown_version: {version}")
    try:
        target = json.loads(versioned.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise DeliveryError(f"rollback_manifest_unreadable: {exc}") from exc
    assets = target.get("assets") or {}
    if not assets:
        raise DeliveryError("rollback_manifest_empty")
    entries = {}
    for record in assets.values():
        sha = record.get("s")
        entries[sha] = {
            "sha256": sha,
            "bytes": record.get("b"),
            "type": record.get("t"),
            "url": record.get("u"),
            "object_path": object_key(sha),
        }
    state = load_state(state_path)
    result = {
        "ok": True,
        "action": "rollback",
        "target_version": version,
        "dry_run": not apply,
        "objects": len(entries),
    }
    if not bucket or not endpoint:
        result["status"] = "DRY_RUN_NO_CLOUD_CONFIG"
        out(json.dumps(result, ensure_ascii=False))
        return result
    if apply and runner is None and shutil.which("aws") is None:
        raise DeliveryError("aws_cli_not_found: install AWS CLI v2 to --apply")

    missing: list[str] = []
    for entry in entries.values():
        problems = head_exists(entry["object_path"], bucket=bucket,
                               endpoint=endpoint, dry=not apply, runner=runner)
        if problems:
            missing.extend(problems)
    if missing:
        result.update({"ok": False, "status": "ROLLBACK_BLOCKED_MISSING_OBJECTS",
                       "missing": missing[:10], "missing_count": len(missing)})
        out(json.dumps(result, ensure_ascii=False))
        raise DeliveryError("rollback_objects_missing")

    data = versioned.read_bytes()
    manifest_entry = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "type": "application/json",
        "content_encoding": "identity",
    }
    with tempfile.TemporaryDirectory(prefix="bb-r2-rb-") as tmp:
        tmp_manifest = Path(tmp) / "manifest.json"
        tmp_manifest.write_bytes(data)
        versioned_key = f"assets/manifest/manifest-{version}.json"
        for key, cache in ((versioned_key, CACHE_IMMUTABLE),
                           ("assets/manifest.json", CACHE_LATEST)):
            if apply:
                ok, _o, err = _run(upload_args(
                    bucket=bucket, endpoint=endpoint, key=key,
                    source=tmp_manifest, entry=manifest_entry, cache=cache),
                    runner)
                if not ok:
                    raise DeliveryError(f"rollback_upload_failed: {key}: {err[:160]}")
            problems = check_head(manifest_entry, key, bucket=bucket,
                                  endpoint=endpoint, cache=cache,
                                  dry=not apply, runner=runner)
            if problems:
                raise DeliveryError(f"rollback_verify_failed: {key}")

    if apply:
        local_index = manifest_dir / f"index-{version}.json"
        if local_index.is_file():
            (manifest_dir / "index.json").write_bytes(local_index.read_bytes())
        releases = state.get("releases", [])
        releases.append({"version": version, "published_ms": int(time.time() * 1000),
                         "reason": "rollback"})
        state["releases"] = releases[-32:]
        state["active"] = version
        write_state(state_path, state)
        result["note"] = "restart the game service to load the pinned index"

    result.update({"status": "ROLLED_BACK" if apply else "DRY_RUN",
                   "active": version if apply else state.get("active")})
    out(json.dumps(result, ensure_ascii=False))
    return result


def write_cors(path: Path, origins: list[str]) -> None:
    policy = {
        "CORSRules": [{
            "AllowedOrigins": origins,
            "AllowedMethods": ["GET", "HEAD"],
            "AllowedHeaders": ["Accept", "Accept-Encoding", "Range",
                               "If-None-Match"],
            "ExposeHeaders": ["ETag", "Content-Length", "Content-Type",
                              "Content-Encoding"],
            "MaxAgeSeconds": 86400,
        }]
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest-dir", default=str(MANIFEST_DIR_DEFAULT))
    parser.add_argument("--bucket", default=os.environ.get("BB_R2_BUCKET", ""))
    parser.add_argument("--endpoint", default=os.environ.get("BB_R2_ENDPOINT", ""))
    parser.add_argument("--apply", action="store_true",
                        help="upload/verify/publish; without it this is a dry-run")
    parser.add_argument("--verify", action="store_true",
                        help="HEAD every canonical object and manifest (no upload)")
    parser.add_argument("--check-integrity", action="store_true",
                        help="hash every local object, not only new ones")
    parser.add_argument("--public-url-aliases", dest="aliases",
                        action="store_true", default=True,
                        help="also upload legacy client URL paths (default on)")
    parser.add_argument("--no-public-url-aliases", dest="aliases",
                        action="store_false")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--rollback", default="",
                        help="repoint the latest manifest to a previous version")
    parser.add_argument("--state", default=None)
    parser.add_argument("--write-cors", default="",
                        help="write an R2 CORS policy JSON and exit")
    parser.add_argument("--cors-origin", action="append", default=[],
                        help="allowed origin for --write-cors (repeatable)")
    args = parser.parse_args(argv)

    manifest_dir = Path(args.manifest_dir)
    state_path = Path(args.state) if args.state else manifest_dir / "r2-state.json"

    if args.write_cors:
        origins = args.cors_origin or [
            "https://august.tail451544.ts.net"]
        write_cors(Path(args.write_cors), origins)
        print(json.dumps({"ok": True, "cors": args.write_cors,
                          "origins": origins}))
        return 0

    try:
        if args.rollback:
            rollback(manifest_dir=manifest_dir, bucket=args.bucket,
                     endpoint=args.endpoint, version=args.rollback,
                     apply=args.apply, state_path=state_path)
            return 0
        if args.verify:
            if not args.bucket or not args.endpoint:
                raise DeliveryError("missing_r2_configuration")
            objects = load_inventory(manifest_dir)
            state = load_state(state_path)
            summary = plan(objects, state, aliases=args.aliases)
            problems: list[str] = []
            for entry in objects:
                problems.extend(check_head(
                    entry, entry["object_path"], bucket=args.bucket,
                    endpoint=args.endpoint, cache=CACHE_IMMUTABLE,
                    dry=False, runner=None))
                alias = summary["alias_map"][entry["sha256"]]
                if alias:
                    problems.extend(check_head(
                        entry, alias, bucket=args.bucket,
                        endpoint=args.endpoint, cache=CACHE_LEGACY,
                        dry=False, runner=None))
            print(json.dumps({"ok": not problems, "checked": len(objects),
                              "problems": problems[:10],
                              "problem_count": len(problems)}))
            return 0 if not problems else 1
        deploy(manifest_dir=manifest_dir, bucket=args.bucket,
               endpoint=args.endpoint, apply=args.apply, aliases=args.aliases,
               workers=args.workers, state_path=state_path,
               verify_hashes=args.check_integrity)
        return 0
    except DeliveryError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

