# Client Asset Pipeline (Bang Bang VIE)

Serving map
- `client/dist` = code (bundles, index.html, entry fallback)
- `/opt/bangbang-vie/assets/html5` = asset payloads and catalogs, served under `/html5/`
- In production nginx aliases `/bangbang-vie/html5/entry/` to `/var/www/bangbang-vie/entry/`

URL rule (mandatory)
- Catalogs store root-relative URLs such as `/html5/assets_m8/lobby_x.png`.
- All DOM boundaries (img src, CSS backgroundImage, Audio src, SWF src, frame backgrounds) must resolve through `H()` in the asset registry bundle. `H()` prefixes the deployment base (`/bangbang-vie`) and is idempotent.
- Do not assign `asset.url` / `stillUrl` directly; that bypasses the base prefix and hits the legacy `/html5/` tree.
- Filenames are content-addressed, so static payloads are served `immutable`; catalogs are `no-cache` + ETag.

Image lifecycle (`Oh.preloadImages`)
- States: UNLOADED -> LOADING -> READY, plus FAILED and EVICTED.
- Deduplicated by resolved URL; concurrent callers share one decode promise.
- Decode is awaited before the asset counts as ready; `decode-timeout` is bounded (default 15s, entry uses 12s).
- Decoded bytes are LRU-bounded by `maxDecodedBytes` (192 MiB). Active entries can be pinned with `pinAssets` / `unpinAssets`.
- `ensureReady(refs)` and `assetState(ref)` expose readiness to scene gates.
- Failures are deduplicated in `window.__bbAssetDiagnostics` (url, reason, detail, count).

Entry readiness (`entry/asset-preload.js`)
- Loads lobby/chrome/loading images before enabling the lobby transition.
- Per-image timeout 12s, batch timeout 25s; essentials must decode or the user gets an explicit reload prompt (never an indefinite spinner).

Battle readiness
- Unchanged server authority. `Nh.prepareScene` prepares map/tank/atlas pages; the client `enterScene` gate only flips render to ready after preparation, and `canControl` additionally requires `objectsReady`.
- Asset URL fixes above apply to battle image/audio/SWF loaders.

Diagnostics
- Open console: `window.__bbAssetDiagnostics` returns `{count,last,failures}`.
- `#m8-shell[data-asset-failures]` is set by the entry gate.

Rollback
- Backups use suffix `.bak-20261204` next to each replaced file; previous registry bundle `ui_asset_registry-63291dc29536.js` is retained.
## B3 runtime cache/scene loading (2026-12-04)

- Battle asset URL rule: the readiness bridge and the M6 loader both request
  `asset.url + "?v=" + asset.sha256`. This is the content identity in the URL and the
  server returns `Cache-Control: public, max-age=31536000, immutable`. Never add a second
  URL scheme for the same bytes; duplicate network downloads are a regression.
- Catalogs are versioned by ETag/mtime and fetched with `cache: "no-cache"`. Do not restore
  `cache: "no-store"` on `m6_asset_catalog.json`, the halo catalog or icon catalogs.
- Pinning: after `prepareScene` finishes, every image decoded for the scene is added to
  `pinnedUrls` and is not evictable. `releaseScene` clears pins and decoded bytes. Effects
  requested later are unpinned and may be evicted.
- Diagnostics: `window.__bbClient` (`state`, `combat`, `canControl`), `window.__bbAssets`
  (`stats()`), `window.__bbReadiness`, `window.__bbReadinessTest.loadOne`.
- Measured budget: 6v6 Robo scene decoded 530–701 MB with the 768 MiB LRU. The contract's
  192 MiB budget is not met by the current asset atlas sizes; reduce assets before lowering
  `maxDecodedBytes`, otherwise `decoded_memory_limit` is thrown.
- Bundles are immutable: after editing `client/dist/bundles/*` create a content-hashed name
  and update `index.html` (import map, modulepreload, script, build id). Do not edit a hashed
  bundle in place.
- Rollback copies: `*.bak-b3`.
