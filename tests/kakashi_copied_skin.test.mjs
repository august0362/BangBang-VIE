// The E Kakashi copied wears the opponent's skin. Skins with their own IDs are
// translated by the server; Naruto's two hand-made skins are drawn here.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const dist = new URL("../client/dist/", import.meta.url);
const { noteCopyTarget } = await import(new URL("bundles/kakashi_shock.js", dist));
const { narutoSkin, sageSequence, trackCloneHit } = await import(new URL("bundles/sage_wind.js", dist));
const registry = readFileSync(new URL("bundles/ui_asset_registry-934f8b9bc9f2.js", dist), "utf8");
const KAKASHI = 10000055, NARUTO = 10000044;
const kakashi = skin => ({ tankId: KAKASHI, externalId: 10644, bbCopySkins: { [NARUTO]: skin } });
const page = "zh_CN/tank/bullet/bullet_xuanwo_e.png";
const catalog = { assets: { "sage/volley.png": "sage", "sage/ink_volley.png": "ink" } };
const drawn = actor => sageSequence(actor, { source: { logical: page } }, catalog).sagePage;

test("the volley uses the skin of the Naruto that was copied", () => {
  assert.equal(drawn(kakashi(10944)), "sage");
  assert.equal(drawn(kakashi(10241)), "ink");
  assert.equal(drawn(kakashi(0)), undefined);
  assert.equal(drawn({ tankId: KAKASHI, externalId: 10644 }), undefined);
  assert.equal(drawn({ tankId: NARUTO, externalId: 10944 }), "sage");
  assert.equal(drawn({ tankId: NARUTO, externalId: 294 }), undefined);
});

test("clone marks keep the skin they were made with", () => {
  const source = kakashi(10241), target = { lifeEpoch: 1 };
  const state = { actors: { 1: source } };
  trackCloneHit(state, target, { casterId: 1, instanceId: 9, stackCount: 1 }, 4500, 0);
  assert.equal(target.cloneHits[1].skin, 10241);
  source.bbCopySkins = { [NARUTO]: 294 };
  assert.equal(target.cloneHits[1].skin, 10241);
});

test("copying records the opponent's skin and the E button reads it", () => {
  const start = registry.indexOf("/*bb-copy-form*/"), end = registry.indexOf(";", start);
  const record = new Function("noteCopyTarget", "n", "i", "t", "bbCopyForm", registry.slice(start, end))
    .bind(null, noteCopyTarget);
  const player = { tankId: KAKASHI, objectId: 1, buffs: { 7: { templateId: 330212, stackCount: 3, receivedAt: 5 } } };
  record(player, { objectId: 2, tankId: NARUTO, externalId: 10944 }, { skillId: 330201 }, () => 0);
  assert.deepEqual(player.bbCopyMark, { id: 2, at: 5, ult: true });
  record(player, { objectId: 3, tankId: 10000064, externalId: 10608 }, { skillId: 470201 }, () => 0);
  assert.equal(player.bbCopyMark.id, 3);
  record(player, { tankId: NARUTO, externalId: null }, { skillId: 330301 }, () => 0);
  assert.deepEqual(player.bbCopySkins, { [NARUTO]: 10944, 10000064: 10608 });
  record(player, { tankId: NARUTO, externalId: null }, { skillId: 330201 }, () => 0);
  assert.equal(narutoSkin({ tankId: KAKASHI, ...player }), 0);
  assert.match(registry, /narutoSkin\(r\)===10241&&s\?\.darkIcons/);
  assert.match(registry, /narutoSkin\(r\)===10944&&s\?\.sageIcons/);
});

test("both importers load the same copy of sage_wind.js", () => {
  const view = readFileSync(new URL("bundles/battle_view-a83da8382125.js", dist), "utf8");
  const version = text => text.match(/sage_wind\.js\?v=(\w+)/)[1];
  assert.equal(version(view), version(registry));
});
