import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
const source = file => readFileSync(new URL('../client/dist/' + file, import.meta.url), 'utf8')

async function open(serverBuild, stored = {}) {
  const parts = {}
  const part = name => parts[name] ??= {dataset: {}, listeners: {}, focus() {}, setAttribute() {}, append(x) { (this.children ??= []).push(x) },
    classList: {add() {}, remove() {}}, addEventListener(type, fn) { this.listeners[type] = fn }, querySelector: q => part('panel ' + q)}
  const timers = [], events = {}, urls = []
  let reloads = 0
  const context = vm.createContext({
    URL, AbortSignal, performance, window: {addEventListener() {}},
    location: {reload() { reloads++ }},
    sessionStorage: {getItem: k => stored[k] ?? null, setItem(k, v) { stored[k] = v }, removeItem(k) { delete stored[k] }},
    setTimeout: (fn, ms) => timers.push({fn, ms}), clearTimeout() {},
    fetch: async url => { urls.push(String(url)); return {ok: true, status: 200, json: async () => ({maintenance: false, clientBuild: serverBuild})} },
    document: {title: 'x', body: part('body'), getElementById: id => id === 'm8-shell' ? part('shell') : null,
      querySelector: q => q.startsWith('meta') ? {content: 'moi'} : part(q), createElement: () => part('panel'),
      addEventListener(type, fn) { events[type] = fn }},
  })
  const code = source('entry/server-status.js').replace(/^import .*$/m, '').replaceAll('import.meta.url', '"https://game.test/vie/html5/entry/server-status.js"')
  vm.runInContext(code, context)
  await new Promise(done => setTimeout(done, 10))
  return {parts, timers, events, urls, stored, reloads: () => reloads}
}

test('the current build keeps playing', async () => {
  const page = await open('moi', {'vie-client-update': 'moi'})
  assert.match(page.urls[0], /auth_config\?build=moi$/)
  assert.equal(page.parts.body?.children, undefined)
  assert.deepEqual(page.stored, {})
})

test('an old build leaves the game at once and reloads itself once', async () => {
  const page = await open('khac')
  assert.equal(page.parts.shell.inert, true)
  assert.equal(page.parts.body.children.length, 1)
  page.events.visibilitychange()
  await new Promise(done => setTimeout(done, 10))
  assert.equal(page.parts.body.children.length, 1)
  assert.equal(page.timers.length, 1)
  page.timers[0].fn()
  assert.equal(page.reloads(), 1)

  const again = await open('khac', page.stored)
  assert.equal(again.timers.length, 0)
  again.parts['panel button'].listeners.click()
  assert.equal(again.reloads(), 1)
})

test('every game connection carries the page build', () => {
  assert.ok(source('bundles/main-8dbfca2011e2.js').includes(`a.searchParams.set("build",document.querySelector('meta[name="bb-runtime-build"]')`))
  assert.ok(source('index.html').includes('<meta name="bb-runtime-build" content="__BB_CLIENT_BUILD__">'))
})
