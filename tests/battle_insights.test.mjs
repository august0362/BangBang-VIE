import test from "node:test";
import assert from "node:assert/strict";
import {BattleInsights, combatTotals, liveHonors, recapGroups, scoreboardRows} from "../client/dist/bundles/battle_insights.js";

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

// A row of the recap packet: [id, name, tank, skill, projectile, slot, phase, school, reflected, amount, count, since]
const hit = (id, name, tank, skill, slot, hp, count = 1, since = 1000, more = {}) =>
  [id, name, tank, skill, more.projectile ?? 0, slot, more.phase ?? 0, more.school ?? "physical", !!more.reflected, hp * 1000, count, since];
const stun = (id, name, tank, skill, slot, effect, ms, since = 500) =>
  [id, name, tank, skill, 0, slot, 0, "", false, 9, effect, ms, 1, since];
const recapOf = (damage, control = []) => ({damage, control, total: damage.reduce((n, row) => n + row[9], 0)});
const catalog = {
  tanks: {10000077: {name: "Zoro"}, 10000052: {name: "Bí Ngô Vương"}},
  skills: {351201: {szName: "居合斩"}, 351301: {szName: "三千世界"}, 373101: {szName: "司马被动"}},
  modePresentation: {skillText: {
    351201: {name: "Cư Hợp Trảm", description: "#COLOR_ff0000_Chém_END##ENTER#xa"}, 351301: {name: "Tam Thiên Thế Giới"},
    467201: {name: "Trảm Vàng"},
  }},
  dependencyManifests: {tanks: {10000077: {skins: {10642: {presentationRemap: {skill: {351201: 467201}}}}}}},
};
const brief = groups => groups.map(group => [group.name, group.hp, group.share, group.rows.map(row => [row.title, row.hp, row.count])]);

test("the death recap groups hits by attacker and merges every hit of one skill", () => {
  const {hp, groups} = recapGroups(recapOf([
    hit(3, "Hà", 10000052, 327201, 1, 300, 2, 4000),
    hit(2, "Long", 10000077, 351201, 1, 200, 1, 900),
    hit(2, "Long", 10000077, 0, 0, 120, 2, 2300),
    hit(2, "Long", 10000077, 0, 0, 80, 1, 0, {school: "true"}),
    hit(2, "Long", 10000077, 351201, 1, 250, 3, 1500, {projectile: 351202, school: "true"}),
    hit(2, "Long", 10000077, 351301, 2, 50),
  ]), catalog, {2: {tankId: 10000077, externalId: 593}});
  assert.equal(hp, 1000);
  assert.deepEqual(brief(groups), [
    ["Long", 700, 70, [["Cư Hợp Trảm", 450, 4], ["Đòn thường", 200, 3], ["Tam Thiên Thế Giới", 50, 1]]],
    ["Hà", 300, 30, [["Chiêu E", 300, 2]]],
  ]);
  const [slash, basic] = groups[0].rows;
  assert.equal(groups[0].tankName, "Zoro");
  assert.equal(groups[0].actor.externalId, 593);
  assert.deepEqual([slash.skill, slash.since, slash.detail], [351201, 900, "Chém\nxa"]);
  assert.deepEqual([basic.skill, basic.since], [0, 0]);
});

test("a skill takes the name of the skin that was worn, and never a Chinese one", () => {
  const {groups: [group]} = recapGroups(recapOf([
    hit(2, "Long", 10000077, 351201, 1, 20), hit(2, "Long", 10000077, 373101, 3, 10),
  ]), catalog, {2: {tankId: 10000077, externalId: 10642}});
  assert.deepEqual(group.rows.map(row => row.title), ["Trảm Vàng", "Nội tại"]);
});

test("towers, minions, the map and unknown sources share one group, apart from the tanks", () => {
  const tower = 3 * 2 ** 26 + 5, monster = 5 * 2 ** 26 + 1;
  const {groups} = recapGroups(recapOf([
    hit(tower, "Pháo Đài (Trung tâm)", 0, 0, -1, 400, 2), hit(tower + 1, "Pháo Đài (Phía đông)", 0, 0, -1, 100),
    hit(monster, "Quái Sắt", 0, 0, -1, 60), hit(0, "", 0, 0, -1, 40), hit(2, "Long", 10000077, 0, -1, 100),
    hit(2, "Long", 10000077, 0, -1, 30, 1, 10, {reflected: true}),
  ]), catalog, {});
  assert.deepEqual(brief(groups), [
    ["Trụ, lính và bản đồ", 600, 82, [["Pháo Đài", 500, 3], ["Quái Sắt", 60, 1], ["Môi trường", 40, 1]]],
    ["Long", 130, 18, [["Sát thương khác", 100, 1], ["Phản sát thương", 30, 1]]],
  ]);
  assert.equal(groups[0].tank, false);
});

test("shown numbers add up to the HP really lost, with fractions and with sources that were cut off", () => {
  const damage = Array.from({length: 7}, (_, i) => hit(2 + i % 3, "T" + i % 3, 10000077, 351201 + i * 100, 1 + i, 33.335 + i / 7));
  const recap = recapOf(damage);
  recap.total += 50_400;
  const {hp, groups} = recapGroups(recap, catalog, {});
  const sum = (list, key) => list.reduce((n, item) => n + item[key], 0);
  assert.equal(hp, Math.round(recap.total / 1000));
  assert.equal(sum(groups, "hp"), hp);
  assert.equal(sum(groups, "share"), 100);
  for (const group of groups) assert.equal(sum(group.rows, "hp"), group.hp);
  assert.equal(groups.find(group => !group.tank).rows[0].title, "Sát thương khác");
  assert.deepEqual(recapGroups({damage: [], control: [], total: 0}, catalog, {}), {hp: 0, groups: []});
});

test("control is shown on the skill that caused it, also when it did no damage", () => {
  const {groups} = recapGroups(recapOf([hit(2, "Long", 10000077, 351201, 1, 90)], [
    stun(2, "Long", 10000077, 351201, 1, 30, 500), stun(2, "Long", 10000077, 351201, 1, 30, 750),
    stun(2, "Long", 10000077, 351201, 1, 201, 2000), stun(3, "Hà", 10000052, 327301, 2, 36, -1, 700),
  ]), catalog, {});
  assert.deepEqual(groups[0].rows[0].controls, [
    {title: "Choáng / hất tung", duration: 750, count: 2}, {title: "Làm chậm", duration: 2000, count: 1},
  ]);
  assert.deepEqual([groups[1].name, groups[1].hp, groups[1].rows[0].title, groups[1].rows[0].since], ["Hà", 0, "Chiêu Space", 700]);
  assert.deepEqual(groups[1].rows[0].controls, [{title: "Định thân", duration: -1, count: 1}]);
});

test("live honors use player kills, the server's MVP and support points, damage and object id", () => {
  const points = (row, support, mvp) => Object.assign(row, {16: support, 17: mvp});
  const rows = scoreboardRows({
    actors: Object.fromEntries([1,2,3,4].map(id => [id, {objectId:id, accountId:20-id, camp:id === 1 ? 1 : 2}])),
    stats: {19:{stats:points([0,5,5,3,0,0,10],300,900)}, 18:{stats:points([2,1,99,9,0,0,20],600,300)},
            17:{stats:points([2,1,1,6,0,0,30],650,310)}, 16:{stats:points([2,1,1,6,0,0,30],650,310)}},
  });
  assert.deepEqual(liveHonors(rows, {camp1:2,camp2:4}).map(x=>x.objectId), [3,1,3]);
  assert.equal(liveHonors(rows, {camp1:2,camp2:2})[0].objectId, 1);
  assert.deepEqual(liveHonors(rows, {camp1:2,camp2:4}, [4,2,4]).map(x=>x.objectId), [4,1,4], "a tie leaves the medal where it is");
  assert.deepEqual(liveHonors([{scores:[0,0,0]}]), [null,null,null]);
});

test("medals beside the tanks and personal KDA update without opening Tab and hide at settlement", t => {
  const element = () => ({
    classList: {toggle() {}}, setAttribute() {}, addEventListener() {}, append() {},
  });
  const original = globalThis.document;
  t.after(() => { globalThis.document = original; });
  globalThis.document = {createElement: element};
  const host = {...element(), ownerDocument: {defaultView: element()}};
  const hud = new BattleInsights(host, {}, () => true);
  const scene = {
    selfAccountId: 7, scores: {camp1: 1, camp2: 0},
    actors: {1: {objectId: 1, accountId: 7, name: "A", camp: 1}, 2: {objectId: 2, accountId: 8, name: "B", camp: 2}},
    stats: {7: {stats: [1,2,9,0]}, 8: {stats: [2,1,7,4]}},
  };
  const points = (account, support, mvp) => Object.assign(scene.stats[account].stats, {16: support, 17: mvp});
  points(7, 0, 800);
  points(8, 400, 500);
  hud.update(scene);
  assert.equal(hud.root.hidden, false);
  assert.equal(hud.backdrop.hidden, true);
  assert.equal(hud.kda.textContent, "2 / 1 / 0 · Tab");
  const medals = id => hud.medals(id).map(medal => medal.kind);
  assert.deepEqual([medals(1), medals(2)], [["kda","kill"], ["assist"]]);
  scene.scores.camp2 = 2;
  scene.stats[8].stats[1] = 3;
  hud.nextHonors = 0;
  hud.update(scene);
  assert.deepEqual([medals(1), medals(2)], [[], ["kda","kill","assist"]]);
  scene.result = {};
  hud.update(scene);
  assert.equal(hud.root.hidden, true);
});
