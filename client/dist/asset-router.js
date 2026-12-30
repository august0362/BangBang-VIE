// Limit routing to public game data. Never forward cookies, API calls or URL queries.
const prefix = new URL(self.registration.scope).pathname.replace(/\/html5\/$/, "");
const source = self.location.origin + prefix;
const mediaPath = /^\/(?:rez\/|html5\/assets(?:_m\d+)?\/|entertainment-assets\/).+\.(?:png|jpe?g|webp|ogg|mp3|wav|map|json)$|^\/html5\/m\w+_(?:catalog|texts)\.json$/i;
const SMALL_BYTES = 65536; // small files are faster from the server's HTTP/2 than from r2.dev's HTTP/1.1
let current, pending, offlineUntil = 0, misses = 0;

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
  const media = Object.entries(data.public_media || {});
  const large = new Set(data.large_media || media.map(([u]) => u));
  const urls = new Map(media.map(([u, sha]) => [u, {sha, bytes: large.has(u) ? Infinity : 0}]));
  for (const {u, s, b} of Object.values(data.assets)) urls.set(u, {sha: s, bytes: b || Infinity});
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

// Start the next source when the current one fails or stays silent; the first good file wins.
function race(sources, wait, signal) {
  const stop = new AbortController();
  signal.addEventListener("abort", () => stop.abort(), {once: true});
  let timer;
  return new Promise((resolve, reject) => {
    let next = 0, failed = 0;
    const arm = ms => {
      clearTimeout(timer);
      if (next < sources.length) timer = setTimeout(start, ms);
    };
    const start = () => {
      if (next >= sources.length || stop.signal.aborted) return;
      const load = sources[next++];
      arm(wait);
      load(stop.signal, arm).then(resolve, error => {
        if (++failed === sources.length || stop.signal.aborted) reject(error);
        else if (failed === next) start();
      });
    };
    start();
  }).finally(() => { clearTimeout(timer); stop.abort(); });
}

async function read(url, options, sha, signal, arm) {
  const response = await fetch(url, {...options, cache: "force-cache", signal});
  if (response.status !== 200) throw new Error("asset");
  // Data is coming: allow time for its size before asking the other source as well.
  arm(4000 + (Number(response.headers.get("Content-Length")) || 0) / 200);
  const bytes = await response.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  if (Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("") !== sha) {
    throw new Error("integrity");
  }
  // Rebuild with decoded bytes, without forwarding gzip headers or CDN cookies.
  return new Response(bytes, {headers: {"Content-Type": response.headers.get("Content-Type") || "application/octet-stream"}});
}

async function serve(req, path, version) {
  // Never hold the first screen back while the file list is still loading.
  const config = await Promise.race([pending || refresh(), new Promise(done => setTimeout(done, 400))]);
  let asset;
  try { asset = config?.urls.get(decodeURIComponent(path)); } catch { /* malformed URL */ }
  const sha = asset?.sha;
  if (!/^[a-f0-9]{64}$/.test(sha) || (/^[a-f0-9]{64}$/.test(version) && version !== sha) || req.headers.has("range")) {
    return fetch(req);
  }
  const server = (signal, arm) => read(source + path + "?v=" + sha,
    {credentials: "same-origin", headers: {"X-BB-Origin": "1"}}, sha, signal, arm);
  const cdn = async (signal, arm) => {
    try {
      const response = await read(config.base + "/objects/" + sha.slice(0, 2) + "/" + sha, {credentials: "omit"}, sha, signal, arm);
      misses = 0;
      return response;
    } catch (error) {
      if (!signal.aborted && ++misses >= 3) {
        misses = 0;
        offlineUntil = Date.now() + 15000;
      }
      throw error;
    }
  };
  try {
    return await race(asset.bytes <= SMALL_BYTES ? [server, cdn] : [cdn, server], 1200, req.signal);
  } catch (error) {
    if (req.signal.aborted) throw error;
    return fetch(req);
  }
}
