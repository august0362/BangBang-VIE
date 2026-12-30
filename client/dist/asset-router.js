// Limit routing to public game data. Never forward cookies, API calls or URL queries.
const prefix = new URL(self.registration.scope).pathname.replace(/\/html5\/$/, "");
const source = self.location.origin + prefix;
const mediaPath = /^\/(?:rez\/|html5\/assets(?:_m\d+)?\/|entertainment-assets\/).+\.(?:png|jpe?g|webp|ogg|mp3|wav|map|json)$|^\/html5\/m\w+_(?:catalog|texts)\.json$/i;
let current, pending, offlineUntil = 0;

async function routing() {
  const response = await fetch(source + "/api/assets/contract.json", {
    cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(2500)
  });
  if (!response.ok) throw new Error("contract");
  const {base, manifest} = await response.json();
  if (!/^https:\/\//.test(base) || !/^[a-f0-9]{64}$/.test(manifest)) return null;
  if (current?.manifest === manifest && current.base === base) return current;
  const index = await fetch(base + "/assets/manifest/manifest-" + manifest + ".json", {
    credentials: "omit", cache: "force-cache", signal: AbortSignal.timeout(4000)
  });
  if (!index.ok) throw new Error("manifest");
  const data = await index.json();
  if (data.version !== manifest) throw new Error("version");
  const urls = new Map(Object.entries(data.public_media || {}));
  for (const {u, s} of Object.values(data.assets)) urls.set(u, s);
  return current = {base, manifest, urls};
}

function refresh() {
  pending = routing().catch(() => {
    offlineUntil = Date.now() + 15000;
    pending = null;
    return null;
  });
  return pending;
}

self.addEventListener("install", event => event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET" || req.headers.has("X-BB-Origin")) return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith(prefix + "/")) return;
  if (req.mode === "navigate") {
    event.waitUntil(refresh());
    return;
  }
  const path = url.pathname.slice(prefix.length);
  if (!mediaPath.test(path) || Date.now() < offlineUntil) return;
  event.respondWith(serve(req, path, url.searchParams.get("v")));
});

async function serve(req, path, version) {
  const config = await (pending || refresh());
  let sha;
  try { sha = config?.urls.get(decodeURIComponent(path)); } catch { /* malformed URL */ }
  if (!/^[a-f0-9]{64}$/.test(sha) || (/^[a-f0-9]{64}$/.test(version) && version !== sha)) {
    return fetch(req);
  }
  const range = req.headers.get("range");
  try {
    const response = await fetch(config.base + "/objects/" + sha.slice(0, 2) + "/" + sha, {
      credentials: "omit", cache: "force-cache", signal: AbortSignal.timeout(6000),
      headers: range ? {Range: range} : {}
    });
    if (!response.ok || (range && response.status !== 206)) throw new Error("asset");
    const bytes = await response.arrayBuffer();
    if (range) {
      const contentRange = response.headers.get("Content-Range");
      if (!contentRange) throw new Error("range");
      return new Response(bytes, {status: 206, headers: {
        "Content-Range": contentRange, "Content-Type": response.headers.get("Content-Type")
      }});
    }
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    if (Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("") !== sha) {
      throw new Error("integrity");
    }
    // Rebuild with decoded bytes, without forwarding gzip headers or CDN cookies.
    return new Response(bytes, {headers: {"Content-Type": response.headers.get("Content-Type") || "application/octet-stream"}});
  } catch (error) {
    if (req.signal.aborted) throw error;
    if (error.name === "TimeoutError" || error.name === "TypeError") offlineUntil = Date.now() + 15000;
    return fetch(req);
  }
}
