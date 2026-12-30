import {test} from "node:test";
import assert from "node:assert/strict";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
const site = new URL("https://example.test/html5/");
globalThis.location = site;
globalThis.window = globalThis;
globalThis.document = {
  baseURI: site.href,
  createElement: () => ({relList: {supports: () => true}, style: {}}),
  getElementById: () => null,
  addEventListener() {},
};
globalThis.addEventListener = () => {};
globalThis.matchMedia = () => ({matches: false});
globalThis.fetch = async input => {
  const path = new URL(input, site).pathname;
  if (path.includes("/api/")) return new Response(null, {status: 404});
  return new Response(read("assets/html5/" + path.split("/").pop()));
};

const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const registry = new URL("client/dist/" + Object.values(imports).find(p => p.startsWith("./bundles/ui_asset_registry-")).split("?")[0], root);
const temp = mkdtempSync(join(tmpdir(), "gundam-strike-"));
const copy = join(temp, "registry.mjs");
writeFileSync(copy, readFileSync(registry, "utf8")
  .replace(/((?:from|import)\s*)"(\.\.?\/[^"]+)"/g, (_, head, path) => head + JSON.stringify(new URL(path, registry).href))
  + "\nexport {kd as retiredTanks, __opUi as opUi, __opBattle as opBattle};");
const {M: Battle, be: Lobby, retiredTanks, opUi, opBattle} = await import(pathToFileURL(copy));
rmSync(temp, {recursive: true, force: true});

const lobby = new Lobby();
await lobby.load();
const battle = new Battle();
const scene = await battle.loadCatalog();

test("Strike 10000072 is no longer in default retired tanks", () => {
  const retired = retiredTanks();
  assert.ok(!retired.includes(10000072), `10000072 should be active, got ${retired}`);
});

test("Gundam garage entry is physical AD with swapped stats and range 620 (idempotent)", () => {
  assert.equal(lobby.garage.tanks["10000019"].type, 1);
  const lv1 = lobby.garage.levels["10000019:1"].stats;
  assert.equal(lv1.iAttack, 268);
  assert.equal(lv1.iEgAtk, 107);
  assert.equal(lv1.iCentesis, 32);
  assert.equal(lv1.iEgCtsis, 18);
  assert.equal(lv1.nFireRange, 620);

  // Calling __opUi again must not double-swap
  opUi(lobby);
  assert.equal(lv1.iAttack, 268);
  assert.equal(lv1.iEgAtk, 107);
  assert.equal(lv1.iCentesis, 32);
  assert.equal(lv1.iEgCtsis, 18);
  assert.equal(lv1.nFireRange, 620);
});

test("Battle catalog registers Strike reveal buff 346402 and patches Gundam/Strike skills", () => {
  const reveal = scene.buffs["346402"];
  assert.ok(reveal, "buff 346402 missing");
  assert.equal(reveal.nEffectType, 32);
  assert.ok(reveal.resources?.szBuffIcon?.url?.startsWith("data:image/svg+xml"));

  for (const id of ["302600", "440100", "602600"]) {
    assert.equal(scene.skills[id].iRange, 620);
    assert.match(scene.skills[id].szDesc, /Vật lý/);
  }
  for (const id of ["302701", "440201", "602701"]) {
    assert.equal(scene.skills[id].iRange, 680);
  }
  for (const id of ["302801", "440301", "602801"]) {
    assert.equal(scene.skills[id].iRange, 700);
    assert.equal(scene.skills[id].iSelectRange, 700);
  }
  for (const id of ["302901", "440401", "602901"]) {
    assert.equal(scene.skills[id].iCoolTime, 10000);
    assert.equal(scene.skills[id].iRange, 620);
  }
  for (const id of ["346201", "617201"]) {
    assert.equal(scene.skills[id].iSRangeParam, 96);
    assert.match(scene.skills[id].szDesc, /Đẩy lùi/);
  }
  for (const id of ["346301", "617301"]) {
    assert.equal(scene.skills[id].iRange, 2400);
    assert.equal(scene.skills[id].iWidth, 128);
    assert.match(scene.skills[id].szDesc, /mép bản đồ/);
  }
  for (const id of ["346401", "617401"]) {
    assert.equal(scene.skills[id].iRange, 720);
    assert.match(scene.skills[id].szDesc, /lộ diện/);
  }
  assert.equal(scene.buffs["302601"].iPersistTime, 2500);
  assert.equal(scene.buffs["302602"].iPersistTime, 2500);
  assert.match(scene.buffs["302601"].szBuffDesc, /135% công vật lý \+ 30% công vật lý sát thương chuẩn/);
  assert.match(scene.skills["302600"].szDesc, /5%/);
  assert.match(scene.skills["302601"].szDesc, /135%.*30%.*82%/);
  assert.match(scene.skills["302701"].szDesc, /5%/);
  assert.match(scene.skills["346301"].szDesc, /8 giây/);
  assert.match(scene.skills["302600"].szDesc, /140%/);
  assert.match(scene.skills["302801"].szDesc, /410%/);
  assert.match(scene.skills["302901"].szDesc, /112%/);
  assert.match(scene.skills["346100"].szDesc, /140%/);
  assert.match(scene.skills["346201"].szDesc, /165%.*280.*1,2 giây/s);
  assert.match(scene.skills["346301"].szDesc, /200% → 690%.*0,4 → 1 giây.*18%/s);
  assert.match(scene.skills["346401"].szDesc, /150%.*260%.*1,6 giây/s);

  // Gundam crystal recommendations include physical attack & basic lifesteal
  const rmd = lobby.crystalPresentation.recommendations["10000019"];
  assert.deepEqual(rmd["3"], [5630101, 5630311, 5630208]);
  assert.deepEqual(rmd["4"], [5640101, 5640311, 5640208]);
  assert.deepEqual(rmd["5"], [5650101, 5650311, 5650208]);

  // Strike SSS skin 10671 is scaled up in battle without altering lobby portrait scale
  const viewBundle = Object.values(imports).find(p => p.startsWith("./bundles/battle_view-")).split("?")[0];
  const viewSrc = read("client/dist/" + viewBundle).toString();
  const battleScaleFn = Function("return (" + viewSrc.match(/export (function battleBodyScale\(externalId\) \{[\s\S]*?\n\})/)[1] + ")")();
  assert.equal(battleScaleFn(10671), 1.14);
  assert.equal(battleScaleFn(543), 1);

  opBattle(scene);
  assert.equal(scene.buffs["346402"].nEffectType, 32);
});
