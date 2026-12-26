import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

test("opening the lobby under /bangbang-vie/ preserves overrides for battle and retry", async () => {
  const site = new URL("https://example.test/bangbang-vie/html5/");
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
  const read = path => readFileSync(new URL("../" + path, import.meta.url));
  const file = "tanks/magneto/portraits/minimap.png";
  const bytes = read("assets/" + file);
  const sha256 = createHash("sha256").update(bytes).digest("hex");
  const url = "/organized-assets/" + file;
  const logical = "zh_CN/avatar/micro/laowan_small.png";
  const icon = {url, logical, sha256, expectedLegacySha256:sha256, sourceUrl:url,
    width:24, height:24, bytes:bytes.length, tankId:10000097, semanticKey:"portraits.minimap"};
  const overrides = {schemaVersion:1, bySourceUrl:{[url]:icon}, byLogical:{[logical]:icon}};
  globalThis.fetch = async input => {
    const path = new URL(input, site).pathname;
    if (path.endsWith("/organized_assets/overrides.json")) return Response.json(overrides);
    if (path.includes("/api/")) return new Response(null, {status:404});
    return new Response(read("assets/html5/" + path.split("/").pop()));
  };
  const html = read("client/dist/index.html").toString();
  const {imports} = JSON.parse(html.match(/<script type="importmap">(.+?)<\/script>/)[1]);
  const module = Object.values(imports).find(p => p.startsWith("./bundles/ui_asset_registry-"));
  const {M: Battle, be: Lobby} = await import(new URL("../client/dist/" + module, import.meta.url));
  const lobby = new Lobby();
  await lobby.load();
  const first = new Battle();
  const catalog = await first.loadCatalog();
  assert.equal(lobby.organizedAssetOverrides.byLogical[logical].url, url);
  assert.equal(catalog.tanks[10000097].hudIcon.url, "/bangbang-vie" + url);
  assert.equal(await first.loadCatalog(), catalog);
  assert.ok(catalog.maps[36]);
  const second = await new Battle().loadCatalog();
  assert.ok(second.maps[36]);
  assert.equal(second.assets[logical].url, "/bangbang-vie" + url);
});
