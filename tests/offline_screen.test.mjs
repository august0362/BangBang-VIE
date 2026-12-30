import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
const source = file => readFileSync(new URL('../client/dist/' + file, import.meta.url), 'utf8')

test('the scene finds every element the maintenance screen creates', () => {
  const screen = source('entry/server-status.js')
  const used = [...source('entry/offline-scene.js').matchAll(/root\.querySelector\('\.([\w-]+)/g)].map(match => match[1])
  assert.deepEqual([...new Set(used)].sort(), ['vie-scene-grain', 'vie-scene-motion', 'vie-scene-themes'])
  for (const name of used) assert.match(screen, new RegExp(`class="${name}[" ]`))
})

test('pages share one version of the maintenance screen, and the game still loads the showcase', () => {
  const version = (page, file) => source(page).match(new RegExp(`entry/${file}\\?v=(\\d+)`))?.[1]
  for (const file of ['offline.css', 'server-status.js']) assert.equal(version('index.html', file), version('offline.html', file))
  assert.ok(version('index.html', 'showcase.js'))
})

test('the login page sends visitors to the maintenance screen', () => {
  const account = source('entry/account.js')
  assert.match(account, /auth_config\?build=/)
  assert.match(account, /if \(config\.maintenance\) \{\s*showMaintenance\(\)/)
})
