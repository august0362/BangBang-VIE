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

function worker(serve, {assets = {}, large, serveOrigin = () => new Response('origin')} = {}) {
  const events = {}, requests = [];
  const self = {location:{origin}, registration:{scope:server + '/html5/'},
    addEventListener(name, fn) { events[name] = fn; }};
  const fetch = async (input, opts) => {
    const url = input.url || input;
    requests.push(url);
    if (url.endsWith('/api/assets/contract.json')) return Response.json({base, manifest});
    if (url.startsWith(base + '/assets/manifest/')) {
      return Response.json({version:manifest, public_media:{[path]:sha}, large_media:large, assets});
    }
    if (url.startsWith(base)) {
      assert.equal(opts.credentials, 'omit');
      return serve(url);
    }
    return serveOrigin(url);
  };
  vm.runInNewContext(source('asset-router.js'), {self, fetch, URL, Response, AbortSignal, AbortController, setTimeout, clearTimeout, crypto:webcrypto});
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
    assert.deepEqual(requests.filter(url=>url.startsWith(server+path)), [server+path+'?v='+sha, server+path]);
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
  assert.equal(calls.at(-1), '/vie'+path+'?v='+sha);
  assert.equal(window.__bbReadiness.cdn_fallbacks,1);
  const n=calls.length;
  await assert.rejects(api.loadOne({base},{u:path},AbortSignal.abort()));
  assert.equal(calls.length,n);
});

test('small battle files come from the server first, large ones from the CDN', async () => {
  const small='/rez/small.png', large='/rez/large.png';
  const assets={a:{u:small,s:sha,b:content.length}, b:{u:large,s:sha,b:900000}};
  const good={assets, serveOrigin:() => new Response(content)};
  const {load, requests} = worker(() => new Response(content), good);
  assert.equal(await (await load(server+small)).text(), content);
  assert.ok(!requests.some(url=>url.includes('/objects/')));
  assert.equal(await (await load(server+large)).text(), content);
  assert.ok(requests.at(-1).startsWith(base+'/objects/'));

  const down=worker(() => new Response(content), {assets, serveOrigin:() => new Response('', {status:502})});
  assert.equal(await (await down.load(server+small)).text(), content);
});

test('a silent CDN hands the file to the server without waiting for a timeout', async () => {
  const {load} = worker(() => new Promise(() => {}), {serveOrigin:() => new Response(content)});
  const began=Date.now();
  assert.equal(await (await load(server+path)).text(), content);
  assert.ok(Date.now()-began<2500);
});

test('one slow file does not stop the room from using the CDN', async () => {
  const window={crypto:webcrypto}, calls=[];
  let failures=1;
  const fetch=async url => {
    calls.push(url);
    if (url.endsWith('contract.json')) return Response.json({base});
    if (url.startsWith(base) && failures-- > 0) throw new TypeError('network');
    return new Response(content);
  };
  vm.runInNewContext(source('entry/asset-readiness.js'), {window,fetch,performance,URL,Uint8Array,location:{pathname:'/vie/html5/',href:server+'/html5/'},
    TextEncoder,TextDecoder,AbortController,setTimeout,clearTimeout});
  const api=window.__bbReadinessTest, object=base+'/objects/'+sha.slice(0,2)+'/'+sha;
  const file={u:path,s:sha};
  assert.equal(await api.loadOne({base},file), '/vie'+path+'?v='+sha);
  assert.equal(await api.loadOne({base},file), object);
  failures=3;
  for (let i=0;i<3;i++) await api.loadOne({base},file);
  calls.length=0;
  await api.loadOne({base},file);
  assert.deepEqual(calls, ['/vie'+path+'?v='+sha]);
});

test('interface files go to the server first unless the file list marks them as large', async () => {
  for (const [large, first] of [[[], server+path+'?v='+sha], [[path], base+'/objects/'+sha.slice(0,2)+'/'+sha]]) {
    const {load, requests} = worker(() => new Response(content), {large, serveOrigin:() => new Response(content)});
    assert.equal(await (await load(server+path)).text(), content);
    assert.equal(requests.at(-1), first);
  }
});
