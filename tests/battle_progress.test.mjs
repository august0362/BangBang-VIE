import {test} from "node:test";
import assert from "node:assert/strict";

const COSTS = [100, 115, 155, 215, 295, 385, 395];
globalThis.document = {
  baseURI: "https://example.test/html5/",
  querySelector: sel => sel.includes("bb-battle-exp") ? {content: JSON.stringify(COSTS)} : null,
};

const {tankLabel, expChange, updateProgress} = await import("../client/dist/bundles/battle_progress.js");

test("tankLabel prefixes level only on base/jungle maps and only for tanks", () => {
  const hero = {objectId: 1, battleLevel: 4};
  const npc = {objectId: 500};
  const st174 = {mapId: 174, actors: {1: hero}};
  const st50 = {mapId: 50, actors: {1: hero}};
  const st70 = {mapId: 70, actors: {1: hero}};
  assert.equal(tankLabel("Gundam", hero, st174), "[4] Gundam");
  assert.equal(tankLabel("Gundam", hero, st50), "[4] Gundam");
  assert.equal(tankLabel("Gundam", hero, st70), "Gundam");
  assert.equal(tankLabel("Lính", npc, st174), "Lính");
});

test("expChange accumulates normal gains and multi-level rollovers accurately", () => {
  const hero = {battleLevel: 1, battleExp: 20};
  assert.deepEqual(expChange(hero, {currentExp: 62}, COSTS), {gain: 42, promoted: 0});
  assert.equal(hero.battleExp, 62);
  // Level up from 1 to 2: server sends 1595 (battleLevel=2), then 1585 (0), then 1585 (25)
  hero.expLevel = 1;
  hero.battleLevel = 2;
  assert.deepEqual(expChange(hero, {currentExp: 0}, COSTS), {gain: 38, promoted: 2});
  assert.deepEqual(expChange(hero, {currentExp: 25}, COSTS), {gain: 25, promoted: 0});
  // Double level up from 2 to 4
  hero.expLevel = 2;
  hero.battleLevel = 4;
  assert.deepEqual(expChange(hero, {currentExp: 10}, COSTS), {gain: (115 - 25) + 155 + 10, promoted: 4});
});

test("updateProgress shows bar on map 174 and hides on non-level maps", () => {
  const nodes = [];
  const hud = {
    info: {},
    make(tag, cls) {
      const el = {className: cls, hidden: false, style: {}, textContent: ""};
      nodes.push(el);
      return el;
    },
  };
  const hero = {battleLevel: 2, battleExp: 50};
  updateProgress(hud, hero, {mapId: 174});
  assert.equal(hud.progress.root.hidden, false);
  assert.equal(hud.progress.level.textContent, 2);
  assert.equal(hud.progress.label.textContent, "EXP 50/115");
  updateProgress(hud, hero, {mapId: 70});
  assert.equal(hud.progress.root.hidden, true);
});
