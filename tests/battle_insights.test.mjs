import test from "node:test";
import assert from "node:assert/strict";
import {combatTotals, scoreboardRows} from "../client/dist/bundles/battle_insights.js";

test("team scoreboard merges live tanks and roster by account, with own K/D/A before the first score packet", () => {
  const scene = {
    selfAccountId: 7, selfKda: {kills: 4, deaths: 2, assists: 6},
    characters: [{accountId: 7, name: "Tôi", camp: 2}, {accountId: 8, name: "Bot", camp: 1}],
    actors: {19: {accountId: 7, tankId: 10000077, externalId: 593}, 20: {accountId: 0}},
    stats: {8: {stats: [2, 3, 99, 5]}},
  };
  const rows = scoreboardRows(scene);
  assert.equal(rows.length, 2);
  assert.deepEqual(rows[0].scores, [3, 2, 5]);
  assert.equal(rows[1].own, true);
  assert.equal(rows[1].externalId, 593);
  assert.deepEqual(rows[1].scores, [4, 2, 6]);
  scene.stats[7] = {stats: [3, 5, 111, 9]};
  assert.deepEqual(scoreboardRows(scene)[1].scores, [5, 3, 9]);
});

test("settlement sums disjoint damage sources and keeps healing and damage taken separate", () => {
  const stats = Array(21).fill(0);
  Object.assign(stats, {6: 1400, 7: 200, 10: 99, 11: 500, 13: 912, 14: 323, 15: 125});
  assert.deepEqual(combatTotals(stats), [1725, 323, 912]);
  assert.deepEqual(combatTotals(), [0, 0, 0]);
});
