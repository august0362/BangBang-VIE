import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

globalThis.document ??= {baseURI: "https://example.test/html5/"};
globalThis.location ??= new URL("https://example.test/html5/");
const root = new URL("../", import.meta.url);
const read = name => JSON.parse(readFileSync(new URL(name, root), "utf8"));
const {LAYOUT, MAP_ID, installJungleMap, installJungleMenu} = await import(new URL("client/dist/bundles/jungle_map.js", root));
const {tankLabel, expChange, collectProgress} = await import(new URL("client/dist/bundles/battle_progress.js", root));

test("only player tanks on the five base maps show their battle level", () => {
  const actor = {objectId: 1, battleLevel: 7};
  for (const mapId of [12, 14, 50, 169, 174, 19]) {
    const state = {actors: {1: actor}, mapId};
    assert.equal(tankLabel("Tank", actor, state), mapId === 19 ? "Tank" : "[7] Tank");
    assert.equal(tankLabel("NPC", {objectId: 2}, state), "NPC");
  }
});

test("share, last hit and level rollover produce one EXP float at the kill", () => {
  const actor = {battleLevel: 1, battleExp: 40}, world = {};
  const send = (currentExp, killHit) => {
    const packet = {x: 456, y: 789, currentExp, killHit};
    collectProgress(world, [{kind: "battleExp", packet, receivedAt: 1000,
      ...expChange(actor, packet, [100, 115, 0])}], {mapId: 174});
  };
  send(90, 0);
  actor.battleLevel++;
  send(0, 1);
  send(20, 1);
  assert.equal(actor.battleExp, 20);
  assert.equal(world.expFloats.length, 1);
  assert.equal(world.expFloats[0].gain, 80);
  assert.equal(world.expFloats[0].kill, 1);
  assert.equal(world.levelNotice.level, 2);
});

function catalog() {
  const row = {nTemplateId: 1, iType: 4, nOpCampId: 0};
  const look = {raw: {}, body: {raw: {}, source: {logical: "zh_CN/tank/body/soldier_body.png"}, directionLayout: {}}, cannon: {}};
  return {
    assets: {"zh_CN/tank/body/soldier_body.png": {}, "zh_CN/swf/buff/buff_halo_red.swf": {}},
    maps: {50: {npcTemplates: Object.fromEntries([1022, 1023, 1122, 1123, 1124, 1125, 2030].map(id => [id, {...row, raw: row, resources: {szImageFile: {logical: `npc/${id}`}}}])), raw: {}}},
    dependencyManifests: {maps: {50: {typedIds: {skill: [300], buff: [], exhibit: []}, logicalResources: ["zh_CN/map/stage50.jpg"], missing: []}}},
    appearances: {39: look, 1093: look, 1094: look, 1095: look, 1096: look},
    aiNPCs: {2432: {}}, aiArms: {6180101: {}, 6180102: {}}, mapNPCs: {}, buffs: {4011: {}, 4016: {}, 4017: {}, 4021: {}},
  };
}

test("client and server use the same walls and buildings", () => {
  const server = read("server/bangbang/gameplay/maps/jungle_map.json");
  for (const key of Object.keys(LAYOUT)) assert.deepEqual(LAYOUT[key], server[key], key);
});

test("every building, minion and monster has a picture on both sides", () => {
  const all = installJungleMap(catalog()), map = all.maps[MAP_ID], manifest = all.dependencyManifests.maps[MAP_ID];
  for (const [, template] of LAYOUT.npcs) {
    const type = map.npcTemplates[template];
    assert.ok(type.resources.szImageFile, String(template));
    if (type.raw.nOpCampId) assert.equal(map.npcTemplates[type.raw.nOpCampId].raw.nOpCampId, template);
  }
  const server = readFileSync(new URL("server/bangbang/gameplay/modes/pvp/jungle_mode.py", root), "utf8");
  const sent = [...new Set(server.match(/\b5000\d{3}\b/g))];
  assert.equal(sent.length, 12);
  for (const id of sent) {
    const npc = all.aiNPCs[id];
    for (const arm of [npc.nArmsId, npc.nOpCampArmsId].filter(Boolean)) {
      assert.ok(all.aiArms[arm], id);
      assert.ok(manifest.typedIds.arms.includes(arm), id);
    }
    assert.ok(manifest.typedIds.npc.includes(Number(id)), id);
  }
  assert.ok(manifest.logicalResources.includes("jungle/stage.jpg"));
  assert.ok(manifest.logicalResources.includes("jungle/red_body.png"));
  assert.ok(!manifest.logicalResources.includes("zh_CN/map/stage50.jpg"));
});

test("the lobby gets a picture and a name", () => {
  const assets = {resources: new Map(), loadingPresentation: {maps: {}, assets: {}}, m3: {maps: {}}, modes: {hudMaps: {50: {}}}};
  installJungleMenu(assets);
  assert.ok(assets.m3.maps[MAP_ID].preview.url);
  assert.ok(assets.loadingPresentation.assets[assets.loadingPresentation.maps[MAP_ID].miniKey].url);
});

test("registry and battle screen know map 174", () => {
  const registry = readFileSync(new URL("client/dist/bundles/ui_asset_registry-934f8b9bc9f2.js", root), "utf8");
  const battle = readFileSync(new URL("client/dist/bundles/battle_view-a83da8382125.js", root), "utf8");
  assert.match(registry, /installJungleMap\(S\),installArt\(S\)/);
  assert.match(registry, /mapId:174,mode:"base_jungle"/);
  assert.match(battle, /new Set\(\[12,14,50,169,174\]\)/);
});
