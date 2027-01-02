// The shop screens read an offer with two currencies, and older offers and receipts as before.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

const read = name => readFileSync(new URL(`../${name}`, import.meta.url), 'utf8')
const catalog = JSON.parse(read('server/bangbang/gameplay/data/normal_shop_catalog.json'))
const account = read('client/dist/bundles/account_ui-xcd064ee38df.js')
const main = read('client/dist/bundles/main-8dbfca2011e2.js')
const cut = (source, from, to) => source.slice(source.indexOf(from), source.indexOf(to, source.indexOf(from)))

const ui = vm.runInNewContext(`const ${cut(account, 'Re=e=>({1:"Xu"', ',Se=')},Se=e=>e!==null&&typeof e=="object"&&!Array.isArray(e);
  ${cut(account, 'function payParts(', 'function payIcon(')}${cut(account, 'function An(', 'function xe(')};({payText, payCan, An})`,
  {A: n => n.toLocaleString('vi-VN'), Nn: [1, 2, 4, 5, 6, 7], ot: v => typeof v === 'string', rn: () => true})
const both = {key: 'primary', coinType: 1, price: 5000, quantity: 1, extra: {coinType: 3, price: 10000}}
const locked = {key: 'alternate', coinType: 3, price: 100000, quantity: 1}
const priced = payments => {
  const value = structuredClone(catalog)
  value.offers.find(o => o.grantKind === 'skin').payments = payments
  return value
}
const wallet = (cash, silver) => ({snapshot: {meta: {character: {currency: {cash, golden: 0, silver}}}}})

test('the catalog check accepts two currencies and refuses a broken second one', () => {
  for (const value of [catalog, priced([both, locked])]) assert.equal(ui.An(value).offers.length, catalog.offers.length)
  for (const extra of [null, {coinType: 1, price: 5}, {coinType: 3, price: 0}, {coinType: 7, price: 5}]) {
    assert.throws(() => ui.An(priced([{...both, extra}, locked])))
  }
})

test('prices are written in full and need every currency', () => {
  assert.equal(ui.payText(both), '5.000 Xu + 10.000 Xu Khóa')
  assert.equal(ui.payText(locked), '100.000 Xu Khóa')
  assert.equal(ui.payText({coinType: 1, price: 2800}), '2.800 Xu')
  assert.deepEqual([[5000, 10000], [5000, 9999], [4999, 10000]].map(w => ui.payCan(wallet(...w), both)), [true, false, false])
})

test('a quote or stored receipt is valid with and without the second currency', () => {
  const check = vm.runInNewContext(`${cut(main, 'function As(', 'function kc(')};As`, {
    je: v => v && typeof v === 'object', ye: (v, max) => Number.isSafeInteger(v) && v > 0 && v <= max,
    _t: v => Number.isSafeInteger(v) && v >= 0, Te: v => typeof v === 'string', Rt: Array.isArray})
  const old = {kind: 'buy', policy: 'all_or_nothing', profile_id: 1, item_id: 2, name: 'x', quantity: 1, goods_id: 3,
    payment: 'primary', coin_type: 1, unit_price: 5000, total_price: 5000, rewards: [{}]}
  const extra = {coin_type: 3, unit_price: 10000, total_price: 10000}
  assert.ok(check(old))
  assert.ok(check({...old, extra}))
  for (const change of [{coin_type: 1}, {total_price: 9999}, {coin_type: 4}]) assert.ok(!check({...old, extra: {...extra, ...change}}))
})

test('the tank selection offers both ways to pay', () => {
  const price = vm.runInNewContext(`${cut(main, 'function bbPrice(', 'function BbSkinCard(')};bbPayment`)
  assert.deepEqual([both, locked].map(row => price(row)), ['5.000 Xu vàng + 10.000 Xu khóa', '100.000 Xu khóa'])
  assert.ok(main.includes('if(!chosen && offer.payments.length>1)return this.chooseSkinPayment('))
})
