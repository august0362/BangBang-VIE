// Run with node --test tests/quanvu_skin.test.mjs after syncing the game assets.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const dist = new URL("../client/dist/", import.meta.url);
const html = readFileSync(new URL("index.html", dist), "utf8");
const { imports } = JSON.parse(html.match(/<script type="importmap">(.+?)<\/script>/)[1]);
const bundle = Object.values(imports).find(url => url.startsWith("./bundles/battle_view-"));
const source = readFileSync(new URL(bundle, dist), "utf8");
// Exercise the shipped renderer without starting the game or connecting to a server.
const start = source.indexOf("}drawPart(") + 1;
const end = source.indexOf("}drawActor(", start) + 1;
assert.ok(start > 0 && end > start, "Could not locate BattleView.drawPart in " + bundle);
const method = source.slice(start, end);
const view = Function("return ({" + method + "})")();
const catalog = JSON.parse(readFileSync(new URL("../../assets/html5/m6_asset_catalog.json", dist), "utf8"));

function bodyFrames(id, frame) {
  const body = catalog.appearances[id].body;
  const derived = catalog.derivedAssets[body.derivedRef];
  const calls = [];
  view.drawFrame = (asset, rect) => {
    calls.push([asset.url, rect.sourceFrame]);
    return true;
  };
  view.drawPart({ ...body, derived }, 0, 0, 0, true, 1000, null, 1,
    { native: { timeline: true, frame } });
  return calls;
}

test("Vo Thanh keeps its hull under each glow frame and draws it once on wrap", () => {
  const [shadow, hull] = bodyFrames(10602, 0);
  assert.match(hull[0], /_body_0\.png$/);
  assert.equal(hull[1], 1);
  assert.deepEqual(bodyFrames(10602, 0), [shadow, hull]);
  for (let frame = 1; frame < 47; frame++) {
    assert.deepEqual(bodyFrames(10602, frame), [shadow, hull, [hull[0], frame + 1]]);
  }
});

test("Pha Quan still draws one complete animated body per frame", () => {
  const calls = bodyFrames(10625, 8);
  assert.equal(calls.length, 2);
  assert.equal(calls[1][1], 9);
});
