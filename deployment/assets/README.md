# Asset Pipeline, CDN Delivery & Battle Readiness

This document is the shared contract between the Server and Client engineers.
The static-delivery/CDN section is owned by B4.

## 1. Build-time pipeline (B1)

```bash
python3 tools/build_asset_manifest.py            # write runtime/asset-manifest/
python3 tools/build_asset_manifest.py --check    # validate only, non-zero on missing deps
python3 tools/build_asset_manifest.py --verify-hashes
```

Inputs are the precomputed catalogs and `assets/tanks/*/manifest.json`. No
source asset is modified and no media is re-hashed per request.

Outputs:

| File | Consumer | Purpose |
| --- | --- | --- |
| `index.json`, `index-<version>.json` | Game Server | Tank/map/mode dependency index (not public) |
| `manifest-<version>.json(.gz)` | Client/CDN | Content-addressed object map |
| `manifest.json` | CDN/dev | Latest manifest (short cache) |
| `object-inventory.json` | B4 deploy | **Authoritative** object key/sha/bytes/MIME/encoding |
| `size-report.json` | CI/deploy | Per-MIME byte/compression report |
| `build-report.json` | CI/deploy | Missing/invalid dependency report |

`object-inventory.json` (`bb-asset-object-inventory/v1`) is the single source
of truth for B4. Each record is:

```json
{
  "asset_id": "000396b1ea38bc24",
  "sha256": "000396b1???fd5f",
  "object_path": "objects/00/000396b1???fd5f",
  "bytes": 16551,
  "type": "image/jpeg",
  "content_encoding": "identity",
  "cache_control": "public, max-age=31536000, immutable",
  "url": "/rez/zh_CN/map/9a535f4a....jpg"
}
```

For `content_encoding == "gzip"` the record also carries `gzip_bytes`; the
stored bytes are `gzip.compress(source, 6)` and are served with
`Content-Encoding: gzip`, so `Content-Length == gzip_bytes` while SHA-256 is
the identity of the decoded content.

## 2. Delivery topology

```
Client -> Browser cache -> Cloudflare edge -> (Smart Tiered Cache) -> R2
Gameplay -> HTTPS/WebSocket -> Game Server -> SQLite
```

* Production: `BB_ASSET_BASE_URL=https://assets.example.com` (R2 custom domain
  behind Cloudflare). The contract and requirements point at R2, so static
  traffic does not traverse the gameplay process.
* Development/emergency: `BB_ASSET_BASE_URL` empty. Nginx exposes
  `/assets/manifest/`, `/assets/objects/`, `/rez/`, `/html5/assets*`, and
  `/entertainment-assets/` through the application fallback.

Static traffic is isolated from gameplay by URL and Nginx location: the asset
locations are outside `limit_req`/`limit_conn`, so asset bursts never share the
gameplay rate-limit budget.

### Public URL mapping (shared client contract)

| Kind | R2 key | Cache-Control |
| --- | --- | --- |
| Canonical object (C-001) | `objects/<sha[0:2]>/<sha>` | `public, max-age=31536000, immutable` |
| Versioned manifest | `assets/manifest/manifest-<version>.json` | `public, max-age=31536000, immutable` |
| Latest pointer | `assets/manifest.json` | `public, max-age=60, must-revalidate` |
| Legacy client URL alias | `html5/???`, `rez/???`, `entertainment-assets/???` (= `<u>` without the leading `/`) | `public, max-age=300, must-revalidate` |

Legacy aliases exist because the current client renders `<base><u>`. They are
mutable because a legacy path is not guaranteed to be content-addressed. The
client's `?v=<sha256>` URL variants are safe to cache indefinitely at Nginx,
but R2 cannot vary a header by query string, so aliases stay short-lived while
the canonical objects and versioned manifest are the long-lived cache layer.

The `/entertainment-assets/` tree maps to `assets/entertainment/` on disk (this
was the missing B1 mapping; fixed here).

### Nginx cache policy

| Path | Cache-Control |
| --- | --- |
| `/assets/objects/<id>` | `public, max-age=31536000, immutable` |
| `/assets/manifest/<version>.json` | `public, max-age=31536000, immutable` |
| `/assets/manifest.json` | `public, max-age=60, must-revalidate` |
| `/api/assets/contract.json` | `public, max-age=60` |
| `/rez/???`, `/html5/assets???`, `/entertainment-assets/???` with `?v=<16-64 hex>` | `public, max-age=31536000, immutable` |
| Same paths without a content version | `public, max-age=300, must-revalidate` |
| `/html5/<catalog>.json` | `no-cache` (ETag revalidation) |
| `/html5/bundles/*` | `public, max-age=31536000, immutable` |
| Authenticated API | `no-store` (unchanged) |

## 3. R2 deployment (B4)

### Preconditions (external, BLOCKED until approved)

1. Approved R2 bucket, custom domain (`assets.example.com`) and CORS policy.
2. `BB_R2_BUCKET`, `BB_R2_ENDPOINT`, `AWS_ACCESS_KEY_ID`,
   `AWS_SECRET_ACCESS_KEY` provided server-side. Credentials never enter the
   repo, a URL, the client, or logs.
3. Explicit distribution authorization and charge approval before `--apply`.

### Commands

```bash
# Dry-run: validates every inventory object locally (SHA-256, size, MIME,
# Content-Encoding) and prints the upload plan. No AWS CLI/credentials needed.
python3 tools/deploy_assets_r2.py

# Hash the full inventory (not only new objects) before a release.
python3 tools/deploy_assets_r2.py --check-integrity

# Upload objects -> HEAD-verify -> versioned manifest -> latest pointer.
export BB_R2_BUCKET=... BB_R2_ENDPOINT=https://<account>.r2.cloudflarestorage.com
export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...
python3 tools/deploy_assets_r2.py --apply

# Verify an existing deployment without uploading.
python3 tools/deploy_assets_r2.py --verify

# CORS policy artifact (apply with aws s3api put-bucket-cors).
python3 tools/deploy_assets_r2.py --write-cors deployment/r2/cors.json \
  --cors-origin https://august.tail451544.ts.net
```

Guarantees enforced by the tool:

* consumes `object-inventory.json`; does not reconstruct object paths from the
  manifest;
* re-hashes every new object and checks byte size, MIME and gzip determinism;
* `--apply` uploads canonical objects and optional public aliases, then HEADs
  every object (length, Content-Type, Content-Encoding, Cache-Control,
  `sha256` metadata) before touching the manifest;
* publishes `manifest-<version>.json` then `assets/manifest.json` **last**;
* state (`r2-state.json`) makes reruns incremental; a versioned manifest is
  skipped when already published; a second run only repoints the latest
  pointer;
* an interrupted run never publishes a manifest: the pointer is repointed only
  after all objects verify;
* immutable objects are never deleted, so rollback only repoints the pointer;
* `--no-public-url-aliases` disables the legacy aliases (contract-only
  consumers that use `/assets/objects/<sha>` still work).

### Cloudflare configuration (exact remaining steps)

1. Create/confirm the R2 bucket and bind the custom domain
   `assets.example.com` (Cloudflare proxied). Keep upload credentials private.
2. Upload with the commands above (one canary object + `--verify` first).
3. CORS: allow `GET, HEAD` from the game origin; expose `ETag`,
   `Content-Length`, `Content-Type`, `Content-Encoding`; allow
   `Accept-Encoding`, `Range`, `If-None-Match`; `MaxAgeSeconds=86400`.
   Use `deployment/r2/cors.json`.
4. Cache Rules (native Cloudflare, no Worker):
   * `assets/manifest/*` and `objects/*` ??? Eligible for cache, Edge TTL long,
     ignore query string (content-addressed).
   * `assets/manifest.json` ??? Edge TTL 60s, respect origin Cache-Control.
   * `html5/*`, `rez/*`, `entertainment-assets/*` ??? respect origin
     Cache-Control; do not force immutable.
5. Enable Smart Tiered Cache for the zone.
6. Set `BB_ASSET_BASE_URL=https://assets.example.com` in the
   `bangbang-vie.service.d/assets.conf` drop-in and `systemctl restart
   bangbang-vie` **only with deployment authorization**.
7. Verify from origin and edge: canary object and manifest reachable, headers,
   CORS preflight, cache HIT/MISS, stale latest, rollback, local fallback.

## 4. Battle asset contract (rooms-v1)

The room protocol is extended additively; legacy clients are unchanged.

1. Capable clients send before matching:
   `{"v":1,"request_id":"...","action":"asset_hello","protocol":1}`
2. The server advertises `asset_contract` via `status`/`subscribe` snapshots:
   `{protocol, manifest, base, manifest_url, readiness_timeout_ms}`.
3. After selection the server resolves dependencies once per
   `(manifest, map, mode, tank/skin set)` and moves the room to
   `asset_phase` `preparing` -> `ready_check`. It emits `assets_required`
   and returns `assets` in snapshots:

```json
{
  "protocol": 1, "manifest": "<version>", "config": "<24-hex>",
  "base": "", "count": 412, "phase": "ready_check",
  "required": [1, 2], "ready": [],
  "groups": {"tank": ["<id>"], "map": ["..."], "mode": ["..."]}
}
```

4. Clients fetch `manifest_url` (immutable) and resolve ids to
   `/assets/objects/<id>` (or `<base><u>`), then acknowledge:

```json
{"v":1,"request_id":"...","action":"battle_ready","ready":true,
 "manifest":"<version>","config":"<config>"}
```

5. Readiness is idempotent, bound to the exact manifest/config signature, and
   rejected with `stale_asset_readiness` otherwise. `BB_ASSET_READY_TIMEOUT`
   (default 12s) bounds the wait; on timeout the room starts and emits
   `assets_timed_out`. Readiness is a loading hint only.

Unmodified clients never send `asset_hello`; the server records
`asset_phase=skipped` and starts immediately.

## 5. Deployment order and retention

1. `build_asset_manifest.py` (generate + validate)
2. upload new content-addressed objects (+ optional aliases)
3. verify every referenced object (HEAD)
4. publish `manifest-<version>.json`
5. publish `assets/manifest.json` last
6. (rollback) repoint `assets/manifest.json` to a verified older version

Retention: immutable objects are never deleted; `r2-state.json` keeps the last
32 releases (B1 prunes local manifests). Deleting old objects is never part of
a rollback.

### Rollback

```bash
# Dry-run first (prints the plan, no writes).
python3 tools/deploy_assets_r2.py --rollback <old-version>

# Verify the old objects exist, then repoint the latest pointer + local index.
python3 tools/deploy_assets_r2.py --rollback <old-version> --apply
# then restart the game service to load the pinned index (with authorization)
```

Rollback aborts with `ROLLBACK_BLOCKED_MISSING_OBJECTS` if any referenced
object is absent; it never publishes a manifest that references missing
objects.

## 6. Capacity & verification

```bash
python3 -m unittest tests.test_asset_delivery -v
python3 -m unittest discover -s tests -p "test_asset_readiness.py" -v
python3 tools/load_battle_readiness.py --players 100
```

`tests/test_asset_delivery.py` covers inventory path mapping, corruption
detection, gzip determinism, dry-run safety, upload ordering, incremental
reruns, interrupted-deploy safety, rollback, and Nginx cache policy. Live
R2/CDN header/CORS/cache-hit evidence stays BLOCKED until authorized
credentials and domain exist.

