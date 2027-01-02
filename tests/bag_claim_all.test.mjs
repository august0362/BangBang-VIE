import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import {ITEM_TEXTS, correctItems, focusBagItem, itemUse, takeBagFocus} from '../client/dist/bundles/bag_texts.js'

const read = file => readFileSync(new URL('../'+file, import.meta.url), 'utf8')
const bundle = file => read('client/dist/bundles/'+file)
const catalog = JSON.parse(read('server/bangbang/gameplay/data/normal_shop_catalog.json'))

test('the happy eggs are boxes and their texts name the real prizes', () => {
  for (const [id, prize] of [[2004062, '188'], [2004063, '1.888']]) {
    const box = catalog.boxes[id]
    assert.equal(box.name, ITEM_TEXTS[id].name)
    assert.equal(box.main_rewards[0].quantity.toLocaleString('vi-VN'), prize)
    assert.ok(ITEM_TEXTS[id].description.includes(prize + ' Xu khóa'))
    assert.equal(itemUse(id, 27), '')
  }
})

test('bag texts: no promise that the game cannot keep, and where the rest is used', () => {
  const items = {3000151: {name: 'Phiếu đổi Skin Tank', description: 'Dùng đổi skin tank !', type: 26}, 3000148: {name: 'x', description: 'y', type: 27}}
  correctItems(items)
  assert.equal(items[3000151].name, 'Phiếu đổi Skin Tank')
  assert.match(items[3000151].description, /cấp 5 lên cấp 6/)
  assert.deepEqual(items[3000148], {name: 'x', description: 'y', type: 27})
  assert.match(itemUse(3000148, 27), /màn Tank/)
  assert.match(itemUse(3700001, 37), /màn Trợ thủ/)
  assert.match(itemUse(2600007, 26), /màn Guild/)
  assert.equal(itemUse(3000151, 26), '')
  assert.equal(itemUse(2009302, 27), '')          // an egg is never called a material
  focusBagItem('2004062')
  assert.deepEqual([takeBagFocus(), takeBagFocus()], [2004062, 0])
})

// Smallest page that quest_ui needs.
class Node {
  constructor(tag, text, cls) { Object.assign(this, {tag, text: text ?? '', className: cls || '', children: [], dataset: {}, style: {}, attrs: {}, classList: {add() {}}}) }
  append(...nodes) { this.children.push(...nodes) }
  replaceChildren(...nodes) { this.children = nodes }
  setAttribute(k, v) { this.attrs[k] = v }
  addEventListener() {} removeEventListener() {} focus() {}
  *all() { yield this; for (const c of this.children) if (c instanceof Node) yield* c.all() }
  find(id) { return [...this.all()].find(n => n.dataset.testid === id) }
  words() { return [...this.all()].map(n => n.text).filter(Boolean).join(' | ') }
}
function questScreen(client, rewards) {
  const source = bundle('quest_ui-x7081ecb5252.js').replace(/^import\{.*?\}from"[^"]+";import\{.*?\}from"[^"]+";/, '')
    .replace('import.meta.url', '"http://x/"').replace(/export\{P as M14QuestUI\};\s*$/, 'P')
  const e = (tag, text, cls) => new Node(tag, text, cls)
  const m = (text, onClick, {className, title, testId} = {}) => Object.assign(new Node('button', text, className), {title, dataset: {testid: testId}, click() { if (!this.disabled) return onClick() }})
  const K = () => ({root: new Node('div'), content: new Node('div')})
  const Ui = vm.runInNewContext(source, {e, m, k: src => new Node('img', '', String(src)), K, URL, queueMicrotask, console})
  return new Ui({host: new Node('div'), client, assets: null, onRewardClaimed: r => rewards.push(r)})
}
function fakeClient(summary, reply) {
  const calls = []
  return {calls, generation: 1, state: {accountId: 7},
    listQuests: async cat => { calls.push('list ' + cat); return {} },
    claimAll: async scope => { calls.push('claimAll ' + scope); await new Promise(r => setTimeout(r, 5)); Object.assign(summary, reply.summary); return reply}}
}
const snapshot = summary => ({phase: 'ready', play: {phase: 'lobby', busy: false}, quests: {revision: 1, summary, byCategory: {}}})

test('claim all: one request for two fast clicks, one summary, then the button is off', async () => {
  const summary = {daily_claimable: 2, main_claimable: 1, event_claimable: 0, ach_claimable: 4}, rewards = []
  const client = fakeClient(summary, {claimed_count: 3, rewards: [{kind: 'item', id: 3000001, name: 'Mảnh Sắt', qty: 30}, {kind: 'currency', id: 'gift', name: 'Xu khóa', qty: 1500}],
    failed: [{id: 9, name: 'Nhiệm vụ 9', message: 'Túi không đủ chỗ.'}], failed_count: 1, honors: [], summary: {daily_claimable: 0, main_claimable: 0}})
  const ui = questScreen(client, rewards)
  ui.update(snapshot(summary))
  await new Promise(r => setTimeout(r, 5))
  const button = ui.body.find('quest-claim-all')
  assert.equal(button.text, 'Nhận tất cả (3)')
  assert.equal(button.disabled, false)
  const first = button.click(), second = button.click()
  assert.equal(ui.body.find('quest-claim-all').disabled, true)
  await Promise.all([first, second])
  assert.equal(client.calls.filter(c => c.startsWith('claimAll')).join(), 'claimAll quests')
  const panel = ui.body.find('quest-received')
  assert.match(panel.words(), /Đã nhận 3 phần thưởng \| Xu khóa ×1\.500 \| Mảnh Sắt ×30 \| 1 phần thưởng chưa nhận được.*Nhiệm vụ 9 \| Túi không đủ chỗ\./)
  assert.equal(rewards.length, 1)
  assert.equal(ui.body.find('quest-claim-all').text, 'Nhận tất cả')
  assert.equal(ui.body.find('quest-claim-all').disabled, true)
  ui.requestClose()                                // first close only leaves the summary
  assert.equal(ui.body.find('quest-received'), undefined)
})

test('claim all of achievements asks for achievements; a second tab that is too late gets a clear line', async () => {
  const summary = {ach_claimable: 4}, rewards = []
  const client = fakeClient(summary, {claimed_count: 0, rewards: [], failed: [], failed_count: 0, honors: [], summary: {ach_claimable: 0}})
  const ui = questScreen(client, rewards)
  ui.category = 'achievements'
  ui.update(snapshot(summary))
  await new Promise(r => setTimeout(r, 5))
  await ui.body.find('quest-claim-all').click()
  assert.ok(client.calls.includes('claimAll achievements'))
  assert.match(ui.body.words(), /Không còn phần thưởng nào để nhận\./)
  assert.equal(rewards.length, 0)
})

test('the client sends and accepts claim_all', () => {
  const main = bundle('main-8dbfca2011e2.js')
  const cut = (from, to) => main.slice(main.indexOf(from), main.indexOf(to, main.indexOf(from)))
  const {Cc, Tc, Ac} = vm.runInNewContext(`${cut('function Cc(', 'function Tc(')}${cut('function Tc(', 'function Ec(')}${cut('function Ac(', 'const da=60014')};({Cc,Tc,Ac})`, {
    ha: () => true, ss: Number.isSafeInteger, ge: (id, body) => body, la: 60010, xc: 1, Sc: 60011, structuredClone,
    D: class { string(s) { this.s = s; return this } finish() { return this.s } },
    _e: class { constructor(s) { this.s = s; this.remaining = 0 } string() { return this.s } },
    en: ok => { if (!ok) throw Error('invalid') }, Pn: v => v && typeof v === 'object',
  })
  assert.deepEqual(JSON.parse(Cc('claim_all', 'r1', {scope: 'quests'})), {v: 1, request_id: 'r1', action: 'claim_all', scope: 'quests'})
  assert.throws(() => Cc('claim_all', 'r1', {scope: 'all'}))
  const reply = Tc({msgId: 60011, payload: JSON.stringify({v: 1, ok: true, action: 'claim_all', request_id: 'r1', summary: {total_claimable: 0}})})
  const next = Ac({revision: 1, summary: {total_claimable: 5}}, reply.quest)
  assert.equal(next.summary.total_claimable, 0)    // the red dot reads this number
  assert.equal(next.dirty, true)
})
