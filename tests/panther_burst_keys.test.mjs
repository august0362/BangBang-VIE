// Black Panther with a charged suit: a short E bursts on the spot, a held E leaps to the cursor without waiting for the release.
import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
const site = new URL("https://example.test/html5/");
globalThis.location = site;
globalThis.window = globalThis;
globalThis.document = {
  baseURI: site.href, createElement: () => ({relList: {supports: () => true}, style: {}}),
  getElementById: () => null, addEventListener() {},
};
globalThis.addEventListener = () => {};
globalThis.matchMedia = () => ({matches: false});
globalThis.fetch = async input => {
  const path = new URL(input, site).pathname;
  if (path.includes("/api/")) return new Response(null, {status: 404});
  return new Response(read("assets/html5/" + path.split("/").pop()));
};

const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const live = prefix => Object.values(imports).find(path => path.startsWith("./bundles/" + prefix));
const {M: Battle} = await import(new URL("client/dist/" + live("ui_asset_registry-"), root));
const scene = await new Battle().loadCatalog();
// Point the input bundle at the live copies, like the page's import map does.
const source = read("client/dist/" + live("visual_fixes-").split("?")[0]).toString().replace(/from"\.\/([^"]+)"/g, (_, name) =>
  "from" + JSON.stringify(new URL(imports["./bundles/" + name] || "./bundles/" + name, new URL("client/dist/", root)).href));
const {B: BattleInput} = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));

const DASH = 375201, BURST = 375433, HERE = 5;
const E = {code: "KeyE", key: "e", keyCode: 69}, SPACE = {code: "Space", key: " ", keyCode: 32};

function panther({quick = true, skillId = BURST, tankId = 10000100, keys = []} = {}) {
  let now = 1000;
  const sent = [], messages = [], handlers = {};
  const me = {objectId: 1, tankId, externalId: 814, hp: 100, mp: 150, lifeEpoch: 1, camp: 1, buffs: {}, position: {x: 500, y: 500}, x: 500, y: 500};
  const slot = (number, id) => ({slot: number, skillId: id, endTime: "0", count: -1, nextChargeTime: "0"});
  const skills = {0: slot(0, 375100), 1: slot(1, skillId), 2: slot(2, 375301), 10: slot(10, 375401)};
  const combat = {actors: {1: me}, skills: {1: skills}, selfObjectId: 1, selfFireRate: 500, clock: {serverTimeMs: "100000", receivedAt: 0}};
  const client = {combat, generation: 1, state: {meta: {settings: {options: {skillSlot: quick ? [1, 2] : [], keyBoardSet: keys}}}},
    canControl: () => true, sceneAssets: {catalog: scene}, useSkill(...args) {sent.push(args); return true;}, move() {}};
  const canvas = {addEventListener: (name, handler) => {handlers[name] = handler;}, focus() {}, removeAttribute() {}, setAttribute() {},
    getBoundingClientRect: () => ({left: 0, top: 0, right: 2000, bottom: 2000, width: 2000, height: 2000})};
  const input = new BattleInput({canvas, client, worldPoint: (x, y) => ({x, y}), now: () => now, onMessage: m => messages.push(m),
    getGeometry: () => ({width: 2000, height: 2000, visibleToSelf: () => true, skillCatalog: scene.skills, buffCatalog: scene.buffs}),
    settingsStore: {get: () => ({gameplay: {autoFire: false}}), subscribe() {}}});
  const press = (type, key) => input["key" + type]({...key, type: "key" + type.toLowerCase(), preventDefault() {}});
  input.activate(now);
  input.pointerMove({clientX: 700, clientY: 560});
  return {input, sent, messages, me, skills, handlers, down: key => press("Down", key), up: key => press("Up", key),
    tick(ms) {for (const end = now + ms; now < end;) {now += 20; input.tick(now);}},
    click() {input.pointerDown({button: 0, type: "mousedown", clientX: 700, clientY: 560});}};
}

test("Ids and the option byte match the server", () => {
  const value = (path, name) => Number(read(path).toString().match(new RegExp(`^${name} = (\\d+)`, "m"))[1]);
  assert.equal(value("server/bangbang/gameplay/tanks/panther.py", "BURST_SKILL"), BURST);
  assert.equal(value("server/bangbang/network/combat_codecs.py", "BURST_HERE_INPUT"), HERE);
  assert.match(source, new RegExp(`burstSkill=${BURST},burstHere=${HERE},burstHoldMs=150`));
});

for (const quick of [true, false]) {
  const name = quick ? "quick cast" : "normal cast";

  test(`A short press bursts where he stands (${name})`, () => {
    const d = panther({quick});
    d.down(E); d.tick(100);
    assert.deepEqual([d.sent, d.input.selectedSlot], [[], 0]);  // No aim circle flashes up.
    d.up(E);
    assert.deepEqual(d.sent, [[1, 0, 500, 500, HERE]]);
    d.tick(600);
    assert.equal(d.sent.length, 1);
  });

  test(`Holding leaps to the cursor at once, without letting go (${name})`, () => {
    const d = panther({quick});
    d.down(E); d.tick(140);
    assert.deepEqual(d.sent, []);
    d.input.pointerMove({clientX: 640, clientY: 500});
    d.tick(20);
    assert.deepEqual(d.sent, [[1, 0, 640, 500, 0]]);
    assert.deepEqual([d.input.selectedSlot, d.input.burstPress], [0, null]);
    // Keeping the key down or letting it go later casts nothing more, not even the dash that is back in the slot.
    d.down(E); d.tick(300);
    d.skills[1].skillId = DASH;
    d.down(E); d.tick(900); d.up(E); d.tick(300);
    assert.equal(d.sent.length, 1);
  });

  test(`A click just after the press does not swallow the burst (${name})`, () => {
    const d = panther({quick});
    d.down(E); d.tick(60); d.click(); d.input.heldFire = false;
    d.tick(200); d.up(E);
    assert.deepEqual(d.sent.filter(([slot]) => slot === 1), [[1, 0, 700, 560, 0]]);
  });
}

test("Escape, lost focus, death, another skill or a drained suit cancels the hold", () => {
  const cancels = {
    escape: d => d.down({code: "Escape", key: "Escape", keyCode: 27}),
    focus: d => d.handlers.blur(),
    death: d => {d.me.dead = true; d.me.hp = 0;},
    "another skill": d => d.input.selectOrCast(2, d.input.now()),
    "HUD button": d => d.input.castFromButton(1),
    drained: d => {d.skills[1].skillId = DASH;},
  };
  for (const [name, cancel] of Object.entries(cancels)) {
    const d = panther({quick: false});
    d.down(E); d.tick(60); cancel(d); d.tick(240); d.up(E);
    assert.deepEqual([d.sent, d.input.burstPress], [[], null], name);
  }
});

test("E bound to the right mouse button works the same way", () => {
  const mouse = {button: 2, type: "mousedown", clientX: 700, clientY: 560}, RIGHT = 1001;
  for (const [held, want] of [[60, [1, 0, 500, 500, HERE]], [200, [1, 0, 700, 560, 0]]]) {
    const d = panther({keys: ["69-1001", "1001-69"]});
    d.input.pointerDown(mouse);
    d.tick(held);
    d.input.bbEndHold(RIGHT);  // What the window does on mouseup.
    assert.deepEqual(d.sent, [want]);
  }
});

test("The HUD button still selects first and leaps on the next click", () => {
  const d = panther();
  assert.equal(d.input.castFromButton(1), true);
  d.click();
  assert.deepEqual(d.sent, [[1, 0, 700, 560, 0]]);
});

test("A press that is not ready says why and sends nothing", () => {
  const d = panther();
  d.skills[1].endTime = "200000";
  d.down(E); d.tick(60); d.up(E);
  assert.deepEqual(d.sent, []);
  assert.equal(d.messages.length, 1);
});

test("The ordinary dash and other tanks' E still cast on key down", () => {
  for (const options of [{skillId: DASH}, {skillId: 375201, tankId: 10000055}]) {
    const d = panther(options);
    d.down(E);
    const now = d.sent.length;
    d.tick(300); d.up(E);
    assert.equal(d.sent.length, 1);
    assert.equal(d.sent[0][4], 0);
    if (!options.tankId) assert.equal(now, 1);  // Kakashi decides on key up, as before.
  }
  const other = panther();
  other.skills[2].skillId = 334021;
  assert.equal(other.input.beginBurst("KeyE", 1000, null), false);
});

test("Space keeps its own key handling", () => {
  const d = panther({quick: false});
  d.down(SPACE); d.up(SPACE);
  assert.deepEqual([d.sent, d.input.selectedSlot], [[], 2]);
});

for (const [id, buff] of [[375301,375302], [375301,375306], [675301,675302], [675301,675306]]) {
  test("Space sends the cursor once, then becomes an instant finale for " + buff, () => {
    const d = panther();
    d.skills[2].skillId = id;
    d.down(SPACE);
    assert.deepEqual(d.sent, [[2, 0, 700, 560, 0]]);
    d.me.buffs[1] = {templateId: buff};
    d.skills[2].endTime = "200000";
    d.down(SPACE);
    d.tick(100);
    d.up(SPACE);
    assert.equal(d.sent.length, 1);
    const hud = d.input.castAvailability(2);
    assert.ok(hud.ready && hud.cooldownIgnored);
    d.down(SPACE);
    d.down(SPACE);
    d.up(SPACE);
    assert.deepEqual(d.sent.slice(1), [[2, 0, 0, 0, 0]]);
    delete d.me.buffs[1];
    assert.equal(d.input.castAvailability(2).ready, false);
  });
}

test("Normal Space and its HUD button finish immediately without another click", () => {
  for (const button of [true, false]) {
    const d = panther({quick: false});
    d.me.buffs[1] = {templateId: 375306};
    if (button) d.input.castFromButton(2);
    else d.down(SPACE);
    assert.deepEqual(d.sent, [[2, 0, 0, 0, 0]]);
  }
});
