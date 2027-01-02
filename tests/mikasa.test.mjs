import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

globalThis.document ??= {baseURI: "https://example.test/html5/"};
globalThis.location ??= new URL("https://example.test/html5/");
const root = new URL("../", import.meta.url);
const {installMikasaBattle} = await import(new URL("client/dist/bundles/mikasa.js", root));
const overrides = readFileSync(new URL("server/bangbang/gameplay/modifiers/skin_catalog_overrides.py", root), "utf8");

const ROPE = "zh_CN/tank/bullet/swf/bullet_sanli02_pf02.swf";
const catalog = () => {
  const part = () => ({raw: {}, animation: {}, directionLayout: {mode: "eight-groups", framesPerDirection: 2}});
  const row = logical => ({resources: {szBulletImage: {logical}}, rendererBinding: {kind: "link"}});
  return {
    appearances: {10649: {externalId: 10649, raw: {}, body: part(), cannon: part()}},
    assets: {[ROPE]: {logical: ROPE, url: "/rope.png"}, "other.png": {logical: "other.png", url: "/other.png"}},
    exhibits: {59221: row(ROPE), 59121: {resources: {}}, 40000: row("other.png")},
    buffs: {475302: {resources: {}, canonicalNativeBuffIds: [475302]}, 474302: {resources: {}}},
    tanks: {10000078: {supportedSkinIds: [10649]}},
    dependencyManifests: {
      tanks: {10000078: {skins: {10649: {externalId: 10649, typedIds: {skill: [475201]}, logicalResources: [ROPE, "other.png"],
        assetUrls: ["/rope.png", "/other.png"], presentationRemap: {skill: {352201: 475201}, buff: {352302: 475302}}}}}},
      runtime: {skill: {475201: {typedIds: {exhibit: [59221]}, logicalResources: [ROPE]}}},
    },
  };
};

test("the SS skin gets its own hook, ids and files", () => {
  const c = catalog();
  installMikasaBattle(c);
  const skin = c.dependencyManifests.tanks[10000078].skins[10648], rope = c.exhibits[59121];
  assert.deepEqual(skin.presentationRemap, {skill: {352201: 474201}, buff: {352302: 474302}});
  assert.deepEqual(skin.typedIds, {skill: [474201]});
  assert.ok(!skin.logicalResources.includes(ROPE) && skin.logicalResources.includes("other.png"));
  assert.deepEqual(c.dependencyManifests.runtime.skill[474201].typedIds, {exhibit: [59121]});
  assert.equal(rope.resources.szBulletImage.derived.mode, "distance-frames");
  assert.equal(rope.resources.szBulletImage.derived.frames.length, 720);
  assert.deepEqual(c.tanks[10000078].supportedSkinIds, [10649, 10648]);
  assert.equal(c.appearances[10648].body.frames.length, 48);
});

test("the SSS skin and other tanks keep their pictures", () => {
  const c = catalog(), before = structuredClone(c);
  installMikasaBattle(c);
  for (const pick of [x => x.exhibits[59221], x => x.exhibits[40000], x => x.appearances[10649], x => x.dependencyManifests.tanks[10000078].skins[10649]]) {
    assert.deepEqual(pick(c), pick(before));
  }
});

test("every hook frame lies inside the packed picture", () => {
  const c = catalog();
  installMikasaBattle(c);
  const page = c.exhibits[59121].resources.szBulletImage;
  for (const f of page.derived.frames) assert.ok(f.sx >= 0 && f.sx + f.w <= page.width && f.sy + f.h <= page.height, JSON.stringify(f));
});

test("the server opens the skin with the same id pairs as the client", () => {
  assert.match(overrides, /\(10000078, 10648\): frozenset\(\(2907813,\)\)/);
  for (const [, base, shown] of overrides.slice(overrides.indexOf("MIKASA_EFFECTS")).split("}\n")[0].matchAll(/'(352\d+)': (\d+)/g)) {
    assert.ok(shown.startsWith("474") && shown.slice(3) === base.slice(3), base);
  }
});
