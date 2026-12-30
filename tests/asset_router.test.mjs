import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash, webcrypto} from 'node:crypto';
import vm from 'node:vm';

const source = file => readFileSync(new URL('../client/dist/' + file, import.meta.url), 'utf8');
const origin = 'https://game.test';
const server = origin + '/vie';
const base = 'https://cdn.test';
const manifest = 'b'.repeat(64);
const content = 'asset data';
const sha = createHash('sha256').update(content).digest('hex');
const path = '/html5/assets_m8/background.png';

function worker(serve) {
  const events = {}, requests = [];
  const self = {location:{origin}, registration:{scope:server + '/html5/'},
    addEventListener(name, fn) { events[name] = fn; }};
  const fetch = async (input, opts) => {
    const url = input.url || input;
    requests.push(url);
    if (url.endsWith('/api/assets/contract.json')) return Response.json({base, manifest});
    if (url.startsWith(base + '/assets/manifest/')) {
      return Response.json({version:manifest, public_media:{[path]:sha}, assets:{}});
    }
    if (url.startsWith(base)) {
      assert.equal(opts.credentials, 'omit');
      return serve(url);
    }
    return new Response('origin');
  };
  vm.runInNewContext(source('asset-router.js'), {self, fetch, URL, Response, AbortSignal, crypto:webcrypto});
  return {requests, load(url, options) {
    let result;
    events.fetch({request:new Request(url, options), respondWith(task) { result=task; }});
    return result;
  }};
}

test('public media uses the immutable CDN object while the backend bypasses the router', async () => {
  const {load, requests} = worker(() => new Response(content));
  for (const url of ['/api/session','/api/assets/contract.json','/html5/bundles/main.js','/html5/index.html']) {
    assert.equal(load(server+url), undefined);
  }
  assert.equal(load('https://other.test/vie'+path), undefined);
  assert.equal(load(server+path, {method:'POST'}), undefined);
  assert.equal(load(server+path, {headers:{'X-BB-Origin':'1'}}), undefined);
  assert.equal(requests.length, 0);
  assert.equal(await (await load(server+path+'?foo=private')).text(), content);
  assert.equal(requests.at(-1), base+'/objects/'+sha.slice(0,2)+'/'+sha);
  assert.equal(requests.length, 3);
});

test('missing or corrupt CDN objects retry the original URL once', async () => {
  for (const serve of [()=>new Response('wrong'), ()=>new Response('',{status:404}), ()=>{throw new TypeError('offline');}]) {
    const {load, requests} = worker(serve);
    assert.equal(await (await load(server+path)).text(), 'origin');
    assert.deepEqual(requests.filter(url=>url===server+path), [server+path]);
  }
});

test('room loads the origin manifest and asset under the deployment prefix if CDN fails', async () => {
  const window={crypto:webcrypto}, calls=[];
  const fetch = async (url, options) => {
    calls.push(url);
    if (url.endsWith('contract.json')) return Response.json({base});
    if (url.startsWith(base)) return new Response('unavailable', {status:503});
    if (url.includes('/assets/manifest/')) return Response.json({version:manifest,assets:{}});
    assert.equal(options.headers['X-BB-Origin'], '1');
    return new Response(content);
  };
  vm.runInNewContext(source('entry/asset-readiness.js'), {window,fetch,performance,URL,location:{pathname:'/vie/html5/',href:server+'/html5/'},
    TextEncoder,TextDecoder,AbortController,setTimeout,clearTimeout});
  const api=window.__bbReadinessTest, signal=new AbortController().signal;
  assert.equal((await api.loadManifest({base,manifest}, 'force-cache', signal)).version, manifest);
  assert.deepEqual(calls.slice(-2), [base, '/vie'].map(p=>p+'/assets/manifest/manifest-'+manifest+'.json'));
  await api.loadOne({base},{u:path,s:sha,b:content.length},signal);
  assert.deepEqual(calls.slice(-2), [base,'/vie'].map(p=>p+path+'?v='+sha));
  assert.equal(window.__bbReadiness.cdn_fallbacks,2);
  const n=calls.length;
  await assert.rejects(api.loadOne({base},{u:path},AbortSignal.abort()));
  assert.equal(calls.length,n);
});
