import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

globalThis.document ??= {baseURI: "https://example.test/html5/"};
globalThis.location ??= new URL("https://example.test/html5/");
const root = new URL("../", import.meta.url);
const {LAYOUT, installHappyMaps} = await import(new URL("client/dist/bundles/happy_maps.js", root));
const {installFoundArt} = await import(new URL("client/dist/bundles/found_art.js", root));
const registry = readFileSync(new URL("client/dist/bundles/ui_asset_registry-934f8b9bc9f2.js", root), "utf8");

test("client and server use the same walls and boxes", () => {
  const server = JSON.parse(readFileSync(new URL("server/bangbang/gameplay/modes/entertainment/happy_maps.json", root), "utf8"));
  assert.deepEqual(LAYOUT, server);
});

test("every box of maps 80 and 81 has a picture", () => {
  const types = new Set(Object.values(LAYOUT).flatMap(map => map.boxes.map(box => box[1])));
  const box = id => ({raw: {nTemplateId: id}, resources: {szImageFile: {logical: `box/${id}.png`}}});
  const other = {npcTemplates: Object.fromEntries([...types].filter(id => id !== 2031).map(id => [id, box(id)]))};
  const catalog = {maps: {7: other, 80: {}, 81: {}}, assets: {},
    dependencyManifests: {maps: {80: {typedIds: {}, logicalResources: []}, 81: {typedIds: {}, logicalResources: []}}}};
  installHappyMaps(catalog);
  for (const [id, {walls, boxes}] of Object.entries(LAYOUT)) {
    const map = catalog.maps[id];
    for (const [, type] of boxes) assert.ok(map.npcTemplates[type].resources.szImageFile, `${id}: ${type}`);
    assert.equal(map.blocks.length, walls.length);
  }
});

test("found pictures fill empty places only", () => {
  const resources = new Map([["zh_CN/icon/item/yinbi.png", "original"]]);
  const full = {bigKey: "big", iconKey: "icon", smallKey: null, smallLegacyKey: null, hallKey: "hall"};
  const empty = {bigKey: null, iconKey: null, smallKey: null, smallLegacyKey: null, hallKey: null};
  const assets = {resources, loadingPresentation: {honors: {}}, accountPresentation: {decorations: {1: full, 2: {...empty}, 3: {...empty}}},
    garage: {items: {1: {icon: "a.png"}, 2: {icon: "a.png"}, 3: {icon: "b.png"}}}};
  installFoundArt(assets);
  assert.equal(resources.get("zh_CN/icon/item/yinbi.png"), "original");
  assert.ok(resources.get(assets.loadingPresentation.honors[10107].key).url);
  assert.deepEqual(assets.accountPresentation.decorations[2], full);
  assert.equal(assets.accountPresentation.decorations[3].bigKey, null);
});

test("the registry runs the new modules before the pictures are attached", () => {
  assert.match(registry, /installMikasaBattle\(S\),installHappyMaps\(S\),installJungleMap\(S\),installArt\(S\)/);
  assert.match(registry, /installFoundArt\(this\),installJungleMenu\(this\),installFullPortraits\(this\)/);
});
