import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const dist = new URL("../client/dist/", import.meta.url);
const html = readFileSync(new URL("index.html", dist), "utf8");
const { imports } = JSON.parse(html.match(/<script type="importmap">(.+?)<\/script>/)[1]);
const registry = Object.values(imports).find(p => p.startsWith("./bundles/ui_asset_registry-"));
globalThis.document = {createElement: () => ({relList: {supports: () => true}})};
const { bB: Hud } = await import(new URL(registry, dist));
const catalog = JSON.parse(readFileSync(new URL("../assets/html5/m7_robo_ui_catalog.json", import.meta.url)));

for (const prefix of ["/bangbang-vie", ""]) {
  test("Robo HUD resolves bitmap URLs once under " + (prefix || "/"), () => {
    document.baseURI = "https://example.test" + prefix + "/html5/";
    const hud = Object.create(Hud.prototype);
    hud.catalog = catalog;
    hud.missing = new Set();
    for (const key of ["alive_bg", "tankStateBg", "imgSkillCellMask", "word_hp", "relive_bg_pvp", "bg_battleKill"]) {
      let src = null, writes = 0;
      const img = {getAttribute: () => src, set src(value) {src = value; writes++;}};
      const asset = hud.bindImage(img, key);
      assert.ok(asset?.url, key);
      assert.equal(src, prefix + asset.url);
      hud.bindImage(img, key);
      hud.bindImage(img, {...asset, url:src});
      assert.equal(writes, 1);
    }
  });
}
