// Kakashi's copied E: range by the Gear/form he copied, and use while stunned.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.document ??= { createElement: () => ({ relList: { supports: () => true } }) };
const registry = await import("../client/dist/bundles/ui_asset_registry-934f8b9bc9f2.js");
const { c3: luffyRow, c4: songokuRow, c5: castRules } = registry;
const load = name => JSON.parse(readFileSync(new URL("../assets/html5/" + name + "_catalog.json", import.meta.url)));
const catalog = load("m6_asset");
const { skills } = catalog;
// Same fields as luffy_data.py and songoku_data.py send; the numbers are only told apart here.
const luffyCombat = { tankId: 10000046, dash: 320901, punch: 320301, space: 320401, markers: [], hakiMarkers: [], stages:
  [0, 1, 2, 3, 4].map(n => ({ dashRange: 200 + n, punchRange: 300 + n, punchWidth: 60 + n })) };
const songokuCombat = { tankId: 10000042, teleport: 316201, stages: [0, 1, 2, 3, 4].map(n => ({ teleportRange: 336 + n })) };
const row = id => skills[id] ?? { nId: id };
const KAKASHI = 10000055;
const kakashi = form => ({ tankId: KAKASHI, bbCopyForm: form });

test("Luffy's dash and punch reach as far as the copied Gear", () => {
  const { dash, punch, stages } = luffyCombat;
  for (const [gear, stage] of stages.entries()) {
    assert.equal(luffyRow(luffyCombat, kakashi(gear), row(dash)).iRange, stage.dashRange);
    const hit = luffyRow(luffyCombat, kakashi(gear), skills[punch]);
    assert.deepEqual([hit.iRange, hit.iSRangeParam], [stage.punchRange, stage.punchWidth]);
  }
  assert.equal(luffyRow(luffyCombat, kakashi(), row(dash)).iRange, stages[0].dashRange);
  const own = skills[330301];
  assert.equal(luffyRow(luffyCombat, kakashi(2), own), own);
});

test("Songoku's teleport reaches as far as the copied form", () => {
  const { teleport, stages } = songokuCombat;
  for (const [form, stage] of stages.entries()) {
    assert.equal(songokuRow(songokuCombat, kakashi(form), skills[teleport]).iRange, stage.teleportRange);
  }
  const own = skills[330201];
  assert.equal(songokuRow(songokuCombat, kakashi(3), own), own);
});

test("the real Luffy and Songoku ignore a copied form", () => {
  const luffy = { tankId: luffyCombat.tankId, buffs: {}, bbCopyForm: 3 };
  assert.equal(luffyRow(luffyCombat, luffy, row(luffyCombat.dash)).iRange, luffyCombat.stages[0].dashRange);
  const goku = { tankId: songokuCombat.tankId, buffs: {}, bbCopyForm: 3 };
  assert.equal(songokuRow(songokuCombat, goku, skills[songokuCombat.teleport]).iRange, songokuCombat.stages[0].teleportRange);
});

test("only Panda's and Teddy's copied E ignore a stun", () => {
  const ignores = (id, tankId = KAKASHI, slot = 1) => castRules(row(id), slot, { tankId }, catalog.skinMaps).ignoreCC;
  assert.equal(ignores(301201), true);
  assert.equal(ignores(306201), true);
  for (const id of [330201, 339201, 320901, 309211, 384211]) assert.equal(ignores(id), false, id);
  assert.equal(ignores(301201, 10000003), true);
  assert.equal(ignores(339201, 10000064), false);
  assert.equal(ignores(330311, KAKASHI, 2), true, "ending Kamui is unchanged");
  assert.equal(ignores(330301, KAKASHI, 2), false);
});

test("the E of every form has its own row for the button and the aim", () => {
  for (const id of [358201, 358501, 358801, 367201, 367601, 365201, 365501, 356201, 356221, 336201, 336601]) {
    assert.equal(skills[id].nId, id);
  }
  assert.deepEqual([358201, 365501, 336601].map(id => skills[id].iRange), [600, 528, 408]);
});
