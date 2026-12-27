import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
const json = name => JSON.parse(read("assets/html5/" + name + ".json"));
const site = new URL("https://example.test/html5/");
globalThis.location = site;
globalThis.document = {
  baseURI: site.href,
  createElement: () => ({relList: {supports: () => true}, style: {}}),
  getElementById: () => null,
  addEventListener() {},
};
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.matchMedia = () => ({matches: false});
globalThis.fetch = async input => {
  const path = new URL(input, site).pathname;
  if (path.includes("/api/")) return new Response(null, {status: 404});
  return new Response(read("assets/html5/" + path.split("/").pop()));
};

// Import a copy whose relative imports are absolute, as in skill_icons.test.mjs.
const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const registry = new URL("client/dist/" + Object.values(imports).find(p => p.startsWith("./bundles/ui_asset_registry-")).split("?")[0], root);
const temp = mkdtempSync(join(tmpdir(), "ma-vuong-"));
const copy = join(temp, "registry.mjs");
writeFileSync(copy, readFileSync(registry, "utf8")
  .replace(/((?:from|import)\s*)"(\.\.?\/[^"]+)"/g, (_, head, path) => head + JSON.stringify(new URL(path, registry).href))
  + "\nexport {Js as sequence};");
const {M: Battle, be: Lobby, sequence} = await import(pathToFileURL(copy));
rmSync(temp, {recursive: true, force: true});

// The real loaders: every content-hash guard runs before the icons are filled.
const lobby = new Lobby();
await lobby.load();
const battle = new Battle();
const hud = await battle.loadRoboCatalog(), scene = await battle.loadCatalog();
const garage = lobby.garage;


test("only Ma Vương throws the spear, the other looks keep their dog", () => {
  const image = id => scene.exhibits[id].resources.szBulletImage;
  assert.equal(image(68231).logical, "mavuong/spear.png");
  assert.match(image(68031).logical, /bullet_yangjian02\.png$/);
  assert.match(image(68131).logical, /bullet_yangjian02_pf01\.png$/);
  assert.equal(image(68231).width / scene.exhibits[68231].nBulletImageFrame, 128);
  assert.equal(scene.exhibits[68131].nBulletImageFrame, "8" * 1);
});

test("every picture matches its size and hash and is loaded with the skin", () => {
  const manifest = scene.dependencyManifests.tanks[10000087].skins[10673];
  for (const name of ["spear", "icon_spear"]) {
    const asset = scene.assets["mavuong/" + name + ".png"];
    const bytes = read("client/dist/bb_icons/" + asset.logical);
    assert.equal(bytes.length, asset.bytes);
    assert.equal(createHash("sha256").update(bytes).digest("hex"), asset.sha256);
    assert.deepEqual([bytes.readUInt32BE(16), bytes.readUInt32BE(20)], [asset.width, asset.height]);
    assert.ok(manifest.logicalResources.includes(asset.logical));
  }
  assert.deepEqual(scene.dependencyManifests.runtime.skill[496501].logicalResources, ["mavuong/spear.png"]);
});

test("the button, garage and tooltip speak of Ma Thương for this skin only", () => {
  for (const [id, name] of [[496201, "Ma Thương Xuất Kích"], [496801, "Thuấn Di Ma Thương"]]) {
    assert.equal(scene.skills[id].szName, name);
    assert.equal(/mavuong\/icon_spear/.test(hud.skills[id].asset.url), id === 496201);
    assert.doesNotMatch(scene.skills[id].szDesc, /Khuyển/);
    assert.match(scene.skills[id].szDesc, /458%/);
  }
  assert.equal(garage.skills["496201:1"].name, "Ma Thương Xuất Kích");
  assert.ok(lobby.get(garage.skills["496201:1"].icon)?.url);
  assert.match(scene.skills[496201].szDesc, /tường nước của Thủy Tinh/);
  assert.match(scene.skills[361201].szDesc, /Khuyển[^]*458%/);
  assert.match(scene.skills[495201].szDesc, /Khuyển[^]*458%/);
});

test("the flying spear resolves to eight drawable frames", () => {
  const exhibit = scene.exhibits[68231];
  const flying = sequence(battle, exhibit.resources.szBulletImage, {kind: "bullet", exhibit});
  // The battle draws nothing when this lookup returns null.
  assert.deepEqual(flying.frames.map(f => [f.sx, f.w, f.h, f.offsetX, f.offsetY]),
    Array.from({length: 8}, (_, i) => [i * 128, 128, 262, -64, -92]));
});
