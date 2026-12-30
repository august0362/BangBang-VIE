/*
 * B2 battle-readiness bridge.
 *
 * The compiled game bundle owns the authenticated GATE WebSocket and the
 * prepareScene -> enterScene -> objectsReady lifecycle. This sidecar sits in
 * front of the native transport and speaks the rooms-v1 readiness messages on
 * the same authenticated connection:
 *
 *   client -> server  asset_hello {protocol:1}
 *   server -> client  assets_required / snapshot.assets {manifest, config, prep, ...}
 *   client -> server  battle_ready {manifest, config, ready}
 *
 * It is a classic script so it patches WebSocket before the deferred module
 * bundle runs. It never sends combat input and never bypasses server authority.
 */
(function () {
  'use strict';
  if (window.__bbReadiness) return;

  var REQUEST = 60006;
  var REPLY = 60007;
  var VERSION_FRAME = 52;
  var DEFAULT_DEADLINE_MS = 12000;
  var ACK_MARGIN_MS = 1200;
  // r2.dev only speaks HTTP/1.1, so the browser runs six CDN downloads at a time. A match needs
  // hundreds of small files: those come from the game server (HTTP/2), large ones from the CDN.
  var SMALL_BYTES = 65536;
  var SMALL_WORKERS = 24;
  var LARGE_WORKERS = 6;
  var STALL_MS = 4000;
  var MAX_CDN_MISSES = 3;
  var MAX_STREAM_BYTES = 1048576;

  var encoder = new TextEncoder();
  var decoder = new TextDecoder();
  var state = {
    cdn_base: '',
    cdn_fallbacks: 0,
    version: 'b2-readiness/1',
    attached: 0,
    hello_sent: 0,
    preparations: 0,
    ready_sent: 0,
    failed_acks: 0,
    last: null,
    error: null,
    events: [],
    inbound: { messages: 0, replies: 0, assets: 0, resyncs: 0, resets: 0 },
  };
  window.__bbReadiness = state;
  // B3 instrumentation only: lets the acceptance harness exercise the exact
  // readiness download path without a second GATE session. No game state.
  window.__bbReadinessTest = { loadOne: loadOne, drain: drain, loadManifest: loadManifest, manifestURL: manifestURL, assetURL: assetURL };

  function note(kind, detail) {
    var entry = { at: Date.now(), kind: kind, detail: detail || null };
    state.events.push(entry);
    if (state.events.length > 64) state.events.shift();
    state.last = entry;
  }

  function u16(view, offset, value) { view.setUint16(offset, value, true); }

  function encodeFrame(mid, body) {
    var out = new Uint8Array(8 + body.length);
    var view = new DataView(out.buffer);
    u16(view, 0, out.length);
    u16(view, 2, mid);
    view.setUint32(4, 0, true);
    out.set(body, 8);
    return out;
  }

  function encodeRoom(message) {
    var json = encoder.encode(JSON.stringify(message));
    var out = new Uint8Array(2 + json.length);
    new DataView(out.buffer).setUint16(0, json.length, true);
    out.set(json, 2);
    return out;
  }

  function decodeRoom(payload) {
    if (payload.length < 2) return null;
    var size = new DataView(payload.buffer, payload.byteOffset, payload.byteLength).getUint16(0, true);
    if (payload.length < 2 + size) return null;
    return JSON.parse(decoder.decode(payload.subarray(2, 2 + size)));
  }

  function deploymentPrefix() {
    var match = /^\/[^/]+\//.exec(location.pathname || '');
    var first = match ? match[0].replace(/\/$/, '') : '';
    return first === '/html5' || first === '' ? '' : first;
  }

  function assetBase(assets) {
    var base = String((assets && assets.base) || '').replace(/\/$/, '');
    return base || deploymentPrefix();
  }

  function manifestPath(assets) {
    return '/assets/manifest/manifest-' + encodeURIComponent(assets.manifest) + '.json';
  }

  function manifestURL(assets) {
    return assetBase(assets) + manifestPath(assets);
  }

  function assetURL(assets, path) {
    var base = assetBase(assets);
    if (/^https?:\/\//i.test(path)) return path;
    return base && path.charAt(0) === '/' ? base + path : path;
  }

  var nextId = 0;
  function requestId(tag) {
    nextId += 1;
    return 'bb-' + tag + '-' + Date.now().toString(36) + '-' + nextId.toString(36);
  }

  // Path of every battle file this page has fully downloaded -> the URL it came from. The scene
  // loader asks here first, so a file fetched from the CDN is not fetched again from the server.
  var ready = Object.create(null);
  window.__bbAssetReady = function (url) {
    try {
      var parsed = new URL(url, location.href);
      var prefix = deploymentPrefix();
      var path = parsed.pathname;
      if (prefix && path.indexOf(prefix + '/') === 0) path = path.slice(prefix.length);
      return ready[path + parsed.search] || '';
    } catch (_) { return ''; }
  };

  // Give up on a source only when no data arrives for a while: a large file on a slow line is fine.
  async function attempt(url, signal, read, cdn) {
    var controller = new AbortController();
    var cancel = function () { controller.abort(); };
    var timer = setTimeout(cancel, STALL_MS);
    if (signal) signal.addEventListener('abort', cancel, {once:true});
    try {
      return await read(url, controller.signal, cdn, function () {
        clearTimeout(timer);
        timer = setTimeout(cancel, STALL_MS);
      });
    } finally {
      clearTimeout(timer);
      if (signal) signal.removeEventListener('abort', cancel);
    }
  }

  // Skip the CDN for a while only after several misses in a row, not after one slow file.
  var retryCdnAt = 0, cdnMisses = 0;
  async function withOrigin(base, cdnPath, path, signal, read, serverFirst) {
    if (signal && signal.aborted) throw signal.reason;
    var server = deploymentPrefix() + path;
    var useCdn = base && Date.now() >= retryCdnAt;
    if (useCdn && serverFirst) {
      try { return await attempt(server, signal, read, false); }
      catch (error) { if (signal && signal.aborted) throw error; }
    }
    if (useCdn) {
      try {
        var result = await attempt(base.replace(/\/$/, '') + cdnPath, signal, read, true);
        cdnMisses = 0;
        return result;
      } catch (error) {
        if (signal && signal.aborted) throw error;
        state.cdn_fallbacks += 1;
        cdnMisses += 1;
        if (cdnMisses >= MAX_CDN_MISSES) { cdnMisses = 0; retryCdnAt = Date.now() + 15000; }
      }
    }
    return read(server, signal, false, function () {});
  }

  async function readBytes(response, progress) {
    var reader = response.body && response.body.getReader && response.body.getReader();
    if (!reader) return response.arrayBuffer();
    var chunks = [], size = 0;
    for (;;) {
      var part = await reader.read();
      if (part.done) break;
      progress();
      chunks.push(part.value);
      size += part.value.length;
    }
    var bytes = new Uint8Array(size), offset = 0;
    chunks.forEach(function (chunk) { bytes.set(chunk, offset); offset += chunk.length; });
    return bytes.buffer;
  }

  function loadManifest(assets, cache, signal) {
    return withOrigin(assets.base, manifestPath(assets), manifestPath(assets),
      signal, async function (url, active, cdn, progress) {
        var response = await fetch(url, {cache:cache, credentials:cdn ? 'omit' : 'same-origin', signal:active});
        if (!response.ok) throw new Error('manifest HTTP ' + response.status);
        progress();
        var manifest = await response.json();
        if (!manifest || !manifest.assets || (manifest.version && manifest.version !== assets.manifest)) {
          throw new Error('Invalid battle manifest');
        }
        return manifest;
      });
  }

  function loadOne(assets, record, signal) {
    var path = record.u, cdnPath = path;
    if (/^[a-f0-9]{64}$/i.test(record.s || '')) {
      path += (path.includes('?') ? '&' : '?') + 'v=' + record.s;
      // Same address as asset-router.js, so the lobby and the match share one cached copy.
      cdnPath = '/objects/' + record.s.slice(0, 2) + '/' + record.s;
    }
    return withOrigin(assets.base, cdnPath, path, signal, async function (url, active, cdn, progress) {
      var response = await fetch(url, {
        cache:'force-cache', signal:active, credentials:cdn ? 'omit' : 'same-origin',
        mode:cdn ? 'cors' : 'same-origin', headers:cdn ? {} : {'X-BB-Origin':'1'},
      });
      if (!response.ok) throw new Error('HTTP ' + response.status + ' ' + url);
      progress();
      var bytes = await readBytes(response, progress);
      if (record.b && record.b !== bytes.byteLength) throw new Error('Wrong asset length');
      if (cdn && record.b && record.s && window.crypto?.subtle) {
        var hash = await window.crypto.subtle.digest('SHA-256', bytes);
        var hex = Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('');
        if (hex !== record.s) throw new Error('Wrong asset hash');
      }
      ready[path] = url;
      return url;
    }, isSmall(record));
  }

  function isSmall(record) { return record.b > 0 && record.b <= SMALL_BYTES; }

  // Small and large files download side by side, each with its own number of workers.
  function drain(records, load, share) {
    function pool(list, workers) {
      var next = 0;
      async function worker() { while (next < list.length) await load(list[next++]); }
      return Array.from({length:Math.min(list.length, Math.ceil(workers * share))}, worker);
    }
    return Promise.all(pool(records.filter(isSmall), SMALL_WORKERS)
      .concat(pool(records.filter(function (r) { return !isSmall(r); }), LARGE_WORKERS)));
  }

  function mergeRequired(assets) {
    var groups = (assets && assets.groups) || {};
    var seen = Object.create(null);
    var ids = [];
    ['tank', 'map', 'mode'].forEach(function (name) {
      (groups[name] || []).forEach(function (id) {
        if (!seen[id]) { seen[id] = true; ids.push(id); }
      });
    });
    return ids;
  }

  // Custom effects (tools/art.py) are nice to have: fetched last while the player waits in the
  // room, never part of the ACK. The scene picks up the ones that are missing after it starts.
  function isEffect(record) { return record.u.indexOf('/html5/assets/custom/') === 0; }

  // A lock is speculative. Only the final, generation-bound list may send an ACK.
  function warmLocked(socket, assets) {
    var key = assets.manifest + ':' + assets.config;
    if (socket.__warmKey === key || socket.__bbReadinessController?.signal.aborted === false &&
        !socket.__bbReadinessActive?.finished_at) return;
    socket.__warmKey = key;
    if (socket.__warmController) socket.__warmController.abort();
    var controller = socket.__warmController = new AbortController();
    var signal = controller.signal;
    loadManifest(assets, 'force-cache', signal)
      .then(async function (manifest) {
        var records = mergeRequired(assets).map(function (id) { return manifest.assets[id]; }).filter(Boolean);
        records = records.filter(function (r) { return !isEffect(r); }).concat(records.filter(isEffect));
        await drain(records, async function (record) {
          if (!signal.aborted) await loadOne(assets, record, signal).catch(function () {});
        }, .7);
      }).catch(function (err) {
        if (!signal.aborted) { socket.__warmKey = ''; note('warm_error', String(err)); }
      });
  }

  function prepareAndAck(socket, assets) {
    if (socket.__warmController) socket.__warmController.abort();
    socket.__warmKey = '';
    var key = String(assets.manifest) + ':' + String(assets.config);
    if (socket.__bbReadinessKey === key) return;
    socket.__bbReadinessKey = key;
    state.preparations += 1;
    var remaining = Number(assets.deadline_remaining_ms || 0);
    var budget = remaining > 0 ? remaining : Number(assets.deadline_ms || DEFAULT_DEADLINE_MS);
    var deadline = performance.now() + Math.max(1000, budget - ACK_MARGIN_MS);
    var controller = new AbortController();
    if (socket.__bbReadinessController) {
      try { socket.__bbReadinessController.abort(); } catch (_) { /* ignore */ }
    }
    socket.__bbReadinessController = controller;
    var timer = setTimeout(function () { controller.abort(); }, Math.max(1000, budget - ACK_MARGIN_MS));
    var info = {
      key: key, manifest: assets.manifest, config: assets.config, prep: assets.prep || '',
      started_at: Date.now(), deadline_ms: budget, required: mergeRequired(assets).length,
      fetched: 0, failed: 0, aborted: false, ready: false,
    };
    socket.__bbReadinessActive = info;
    state.current = info;
    note('prepare', info);

    loadManifest(assets, 'force-cache', controller.signal)
      .then(function (manifest) {
        var records = mergeRequired(assets).map(function (id) {
          return (manifest.assets || {})[id];
        }).filter(Boolean);
        info.failed = info.required - records.length;
        records = records.filter(function (record) { return !isEffect(record); });
        info.records = records.length;
        info.required = info.records + info.failed;
        var lastReport = -Infinity;
        function report() {
          if (controller.signal.aborted || socket.__bbReadinessActive !== info) return;
          var percent = Math.floor(100 * info.fetched / Math.max(info.required, 1));
          if (performance.now() - lastReport < 250 && percent !== 100) return;
          lastReport = performance.now();
          send(socket, encodeFrame(REQUEST, encodeRoom({
            v:1, request_id:requestId('progress'), action:'asset_progress',
            config:assets.config, percent:percent
          })));
        }
        return drain(records, function (record) {
          if (controller.signal.aborted) { info.aborted = true; return; }
          return loadOne(assets, record, controller.signal).then(function () {
            info.fetched += 1;
            report();
          }, function (error) {
            if (controller.signal.aborted) { info.aborted = true; return; }
            info.failed += 1;
            note('asset_error', { url: record.u, error: String(error) });
          });
        }, 1);
      })
      .catch(function (error) {
        info.aborted = controller.signal.aborted;
        state.error = String(error);
        note('prepare_error', String(error));
      })
      .then(function () {
        clearTimeout(timer);
        if (socket.__bbReadinessActive !== info) return;
        var complete = !info.aborted && info.failed === 0 && info.records === info.fetched;
        info.ready = complete;
        info.finished_at = Date.now();
        if (complete) state.ready_sent += 1; else state.failed_acks += 1;
        note(complete ? 'battle_ready' : 'battle_not_ready', {
          manifest: info.manifest, required: info.required, fetched: info.fetched,
          failed: info.failed, aborted: info.aborted,
        });
        send(socket, encodeFrame(REQUEST, encodeRoom({
          v: 1, request_id: requestId('ready'), action: 'battle_ready',
          manifest: info.manifest, config: info.config, ready: complete,
        })));
      });
  }

  function send(socket, bytes) {
    try {
      if (socket.readyState === 1) socket.send(bytes);
    } catch (error) {
      state.error = String(error);
    }
  }

  function sendHelloOnce(socket, attempt) {
    state.hello_sent += 1;
    send(socket, encodeFrame(REQUEST, encodeRoom({
      v: 1, request_id: requestId('hello'), action: 'asset_hello', protocol: 1,
    })));
    note('asset_hello', { protocol: 1, attempt: attempt });
  }

  function armHello(socket) {
    if (socket.__bbReadinessHelloArmed) return;
    socket.__bbReadinessHelloArmed = true;
    var attempt = 0;
    (function fire() {
      if (attempt >= 3) return;
      attempt += 1;
      sendHelloOnce(socket, attempt);
      setTimeout(fire, attempt === 1 ? 500 : 1500);
    })();
  }

  function attach(socket) {
    if (!socket || socket.__bbReadinessAttached) return;
    socket.__bbReadinessAttached = true;
    state.attached += 1;
    var buffer = new Uint8Array(0);
    var originalSend = socket.send;
    socket.send = function (data) {
      var result;
      try {
        result = originalSend.apply(this, arguments);
      } finally {
        try {
          if (data && data.byteLength >= 10) {
            var bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
            var mid = new DataView(bytes.buffer, bytes.byteOffset, 8).getUint16(2, true);
            if (mid === 165) {
              socket.__bbReadinessSawSync = true;
              setTimeout(function () {
                if (socket.__bbReadinessSawSync) armHello(socket);
              }, 8000);
            }
            if (mid === REQUEST && socket.__bbReadinessSawSync) {
              var message = null;
              try { message = decodeRoom(bytes.subarray(8)); } catch (_) { message = null; }
              var action = message && message.action;
              // Trigger on the app's own post-sync room request. This matches
              // the native _register() timing and avoids closing the GATE early.
              if (action && action !== 'asset_hello' && action !== 'battle_ready') {
                note('room_action', { action: action });
                armHello(socket);
              }
            }
          }
        } catch (_) { /* observation only */ }
      }
      return result;
    };
    socket.addEventListener('close', function (event) {
      if (socket.__warmController) socket.__warmController.abort();
      if (socket.__bbReadinessController) socket.__bbReadinessController.abort();
      note('gate_close', { code: event.code, reason: event.reason || '' });
    });
    socket.addEventListener('message', function (event) {
      if (typeof event.data === 'string' || !(event.data instanceof ArrayBuffer)) return;
      state.inbound.messages += 1;
      var chunk = new Uint8Array(event.data);
      if (buffer.length + chunk.length > MAX_STREAM_BYTES) {
        buffer = new Uint8Array(0);
        state.inbound.resets += 1;
      }
      var joined = new Uint8Array(buffer.length + chunk.length);
      joined.set(buffer, 0);
      joined.set(chunk, buffer.length);
      buffer = joined;
      var offset = 0;
      while (buffer.length - offset >= 2) {
        var view = new DataView(buffer.buffer, buffer.byteOffset + offset, buffer.length - offset);
        var length = view.getUint16(0, true);
        if (length < 8) {
          // The native relay can preface a frame with a 2-byte keepalive
          // (00 00). Resynchronise instead of stalling the whole stream.
          offset += 2;
          state.inbound.resyncs += 1;
          continue;
        }
        if (buffer.length - offset < length) break;
        var mid = view.getUint16(2, true);
        var payload = buffer.subarray(offset + 8, offset + length);
        offset += length;
        if (mid !== REPLY) continue;
        state.inbound.replies += 1;
        var message;
        try { message = decodeRoom(payload); } catch (_) { continue; }
        if (message && message.warmup) warmLocked(socket, message.warmup);
        if (message && !message.room && socket.__warmController) {
          socket.__warmController.abort();
          socket.__warmKey = '';
        }
        if (message && message.assets && message.assets.manifest && message.assets.config) {
          state.inbound.assets += 1;
          var assets = message.assets;
          if (assets.phase === 'preparing' || assets.phase === 'ready_check') {
            prepareAndAck(socket, assets);
          }
        }
      }
      buffer = buffer.slice(offset);
    });
  }

  // In the lobby, quietly fetch every battle map, so entering a room only needs the tanks.
  async function warmMaps(contract) {
    var line = window.navigator && window.navigator.connection;
    if (line && (line.saveData || /2g/.test(line.effectiveType || ''))) return;
    var pause = function (ms) { return new Promise(function (done) { setTimeout(done, ms); }); };
    async function lobby() {
      for (;;) {
        var shell = window.document.getElementById('m8-shell');
        var loading = state.current && !state.current.finished_at;
        if (!loading && shell && !shell.dataset.assetLoading && /^(lobby|hall|room)/.test(shell.dataset.screen || '')) return;
        await pause(1500);
      }
    }
    await lobby();
    await pause(2500);
    var response = await fetch(deploymentPrefix() + '/api/assets/warm.json', {cache:'no-cache', credentials:'same-origin'});
    if (!response.ok) return;
    var ids = (await response.json()).ids || [];
    var assets = {base:state.cdn_base, manifest:contract.manifest};
    var manifest = await loadManifest(assets, 'force-cache');
    var records = ids.map(function (id) { return manifest.assets[id]; }).filter(Boolean);
    await drain(records, async function (record) {
      await lobby();
      await loadOne(assets, record).then(function () { state.warmed = (state.warmed || 0) + 1; }, function () {});
    }, .3);
    note('maps_warm', {files:state.warmed || 0});
  }

  var CDN_PATH = /^\/(?:rez|html5\/assets[^/]*|entertainment-assets)\//;
  window.__bbAssetCdn = function (path) {
    if (!state.cdn_base || typeof path !== 'string') return '';
    var prefix = deploymentPrefix();
    if (prefix && path.indexOf(prefix + '/') === 0) path = path.slice(prefix.length);
    return CDN_PATH.test(path) ? state.cdn_base + path : '';
  };
  window.__bbAssetCdnFail = function () { state.cdn_fallbacks += 1; };
  try {
    fetch(deploymentPrefix() + '/api/assets/contract.json', { cache: 'no-cache', credentials: 'same-origin' })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (contract) {
        var base = String((contract && contract.base) || '').replace(/\/$/, '');
        if (/^https:\/\//i.test(base)) {
          state.cdn_base = base;
          if (window.document) warmMaps(contract).catch(function (error) { note('warm_error', String(error)); });
          if (window.navigator?.serviceWorker && /\/html5\//.test(location.pathname)) {
            window.navigator.serviceWorker.register(deploymentPrefix() + '/html5/asset-router.js',
              {scope:deploymentPrefix() + '/html5/', updateViaCache:'none'}).catch(function () {});
          }
        }
      }, function () { /* local origin only */ });
  } catch (_) { /* local origin only */ }

  var NativeWebSocket = window.WebSocket;
  if (typeof NativeWebSocket === 'function') {
    var Patched = function (url, protocols) {
      var socket = protocols === undefined
        ? new NativeWebSocket(url)
        : new NativeWebSocket(url, protocols);
      try {
        if (String(url).indexOf('role=GATE') !== -1) attach(socket);
      } catch (_) { /* never break the game socket */ }
      return socket;
    };
    Patched.prototype = NativeWebSocket.prototype;
    Object.setPrototypeOf(Patched, NativeWebSocket);
    window.WebSocket = Patched;
  }
})();
