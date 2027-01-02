import { artBytes, pictureSize } from "./art_file.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import {
  erlangEyeScale,
  erlangLook,
  erlangMarkedCount,
  erlangPlantIcon,
  erlangSkillFx,
  erlangSkillRange,
  erlangSlashScale,
  erlangUltScale,
} from "../client/dist/bundles/duong_tien.js";
import {zoroSkillFx} from "../client/dist/bundles/zoro.js";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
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

const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const registry = new URL("client/dist/" + Object.values(imports).find(p => p.startsWith("./bundles/ui_asset_registry-")).split("?")[0], root);
const temp = mkdtempSync(join(tmpdir(), "duong-tien-"));
const copy = join(temp, "registry.mjs");
writeFileSync(copy, readFileSync(registry, "utf8")
  .replace(/((?:from|import)\s*)"(\.\.?\/[^"]+)"/g, (_, head, path) => head + JSON.stringify(new URL(path, registry).href))
  + "\nexport {X0 as hudButtons, Js as sequence, Fu as castMode, q0 as hudBuffs};");
const {M: Battle, be: Lobby, battleInsightIcon, hudButtons, sequence, castMode, hudBuffs} = await import(pathToFileURL(copy));
rmSync(temp, {recursive: true, force: true});

const lobby = new Lobby();
await lobby.load();
const battle = new Battle();
const hud = await battle.loadRoboCatalog(), scene = await battle.loadCatalog();
const garage = lobby.garage;

const EXPECTED = {
  raise: [1400, 260],
  plant: [2400, 1560],
  whirl: [1760, 1320],
  ring: [2400, 1800],
  eye: [816, 213],
  mark: [512, 64],
  icon_plant: [128, 128],
  icon_mark: [64, 64],
  icon_bavuong: [64, 64],
};
const LOOKS = {691: "base", 692: "base", 693: "base", 10672: "gold", 10673: "red"};

test("all 27 PNG assets match contract sizes, byte lengths and sha256", () => {
  for (const look of ["base", "gold", "red"]) {
    for (const [prefix, [w, h]] of Object.entries(EXPECTED)) {
      const logical = `duongtien/${prefix}_${look}.png`;
      const asset = scene.assets[logical];
      assert.ok(asset, logical);
      const bytes = artBytes(asset);
      assert.equal(bytes.length, asset.bytes, logical);
      assert.equal(createHash("sha256").update(bytes).digest("hex"), asset.sha256, logical);
      assert.deepEqual(pictureSize(bytes), [w, h], logical);
    }
  }
});

test("each skin manifest preloads only its own 9 PNGs", () => {
  const tank = scene.dependencyManifests.tanks[10000087];
  for (const [ext, look] of Object.entries(LOOKS)) {
    const manifest = tank.baseByExternal[ext] ?? tank.skins[ext];
    const own = manifest.logicalResources.filter(r => r.startsWith("duongtien/")).sort();
    const expected = Object.keys(EXPECTED).map(p => `duongtien/${p}_${look}.png`).sort();
    assert.deepEqual(own, expected, `skin ${ext}`);
  }
});

test("exhibits, plant skill, ring skill and 7s mark buff are wired properly", () => {
  for (const [exId, look] of [[68041, "base"], [68141, "gold"], [68241, "red"]]) {
    const ex = scene.exhibits[exId];
    assert.equal(ex.resources.szBulletImage.logical, `duongtien/eye_${look}.png`);
    assert.equal(ex.nBulletImageFrame, 8);
    assert.equal(ex.resources.szBulletImage.width / 8, 102);
    assert.equal(ex.resources.szBulletImage.height, 213);
    // The battle draws nothing when this lookup returns null.
    const flying = sequence(battle, ex.resources.szBulletImage, {kind: "bullet", exhibit: ex});
    assert.deepEqual(flying.frames.map(f => [f.sx, f.w, f.h, f.offsetX, f.offsetY]),
      Array.from({length: 8}, (_, i) => [i * 102, 102, 213, -51, -106]));
  }
  for (const [skillId, exId, look] of [[361601, 68071, "base"], [495601, 68171, "gold"], [496601, 68271, "red"]]) {
    assert.equal(scene.skills[skillId].iSkillEffectId, exId);
    assert.equal(scene.skills[skillId].iChargeEffectId, null);
    assert.equal(scene.skills[skillId].iSRangeParam, 360);
    assert.equal(scene.exhibits[exId].resources.szFireEffectSwf.logical, `duongtien/whirl_${look}.png`);
  }
  assert.equal(scene.skills[361611].iChargeEffectId, 689611);
  assert.equal(scene.skills[361611].iSkillEffectId, 689612);
  assert.equal(scene.skills[361611].iRange, 400);
  assert.equal(scene.skills[361611].iSRangeType, 2);
  assert.equal(scene.skills[361611].iSRangeParam, 60);
  assert.equal(scene.exhibits[689612].bbShake, 2);
  assert.equal(scene.exhibits[689612].resources.szFireSound.logical, "zh_CN/sound/bullet/guanyu4.mp3");
  const slam = sequence(battle, scene.exhibits[689612].resources.szFireEffectSwf);
  assert.equal(slam.frames.length, 15);
  assert.deepEqual([slam.frames[0].w, slam.frames[0].h, slam.frames[0].offsetX, slam.frames[0].offsetY], [480, 520, -240, -460]);
  assert.equal(scene.skills[361411].iSkillEffectId, 689411);
  assert.equal(erlangSkillFx(scene.exhibits[689611], {externalId: 10672}).logical, "duongtien/raise_gold.png");
  assert.equal(erlangSkillFx(scene.exhibits[689612], {externalId: 10673}).logical, "duongtien/plant_red.png");
  assert.equal(erlangSkillFx(scene.exhibits[689411], {tankId: 10000055, bbCopySkins: {10000087: 10673}}).logical, "duongtien/ring_red.png");
  // The battle asks Zoro first, then Dương Tiễn: Zoro must not answer for these effects.
  for (const [exhibitId, name] of [[689611, "raise"], [689612, "plant"], [689411, "ring"]]) {
    for (const [skin, look] of [[691, "base"], [10672, "gold"], [10673, "red"]]) {
      const exhibit = scene.exhibits[exhibitId];
      for (const caster of [{tankId: 10000087, externalId: skin}, {tankId: 10000055, bbCopySkins: {10000087: skin}}]) {
        const fx = zoroSkillFx(exhibit, {targetId: 0}, caster) || erlangSkillFx(exhibit, caster);
        assert.equal(fx.logical, `duongtien/${name}_${look}.png`);
      }
    }
  }
  for (const [buffId, look] of [[361403, "base"], [495403, "gold"], [496403, "red"]]) {
    const buff = scene.buffs[buffId];
    assert.equal(buff.iPersistTime, 7000);
    assert.equal(buff.resources.szBuffIcon.logical, `duongtien/icon_mark_${look}.png`);
    assert.equal(buff.resources.szBuffSwf.logical, `duongtien/mark_${look}.png`);
    assert.ok(buff.resources.szBuffSwf.derived.frames[0].offsetY <= -64);
  }
  for (const buffId of [361404, 495404, 496404, 361405, 495405, 496405]) {
    assert.equal(scene.buffs[buffId].iPersistTime, 7000);
  }
});

test("Bá Vương buff 361621 is wired and renders the right skin icon on the HUD", () => {
  const buff = scene.buffs[361621];
  assert.ok(buff);
  assert.equal(buff.szBuffName, "Bá Vương");
  assert.equal(buff.iPersistTime, 3000);
  assert.equal(buff.hudVisible, true);
  assert.equal(buff.resources.szBuffIcon.logical, "duongtien/icon_bavuong_base.png");
  assert.equal(buff.bbSkinIcons[10672].logical, "duongtien/icon_bavuong_gold.png");
  assert.equal(buff.bbSkinIcons[10673].logical, "duongtien/icon_bavuong_red.png");
  for (const [ext, look] of [[691, "base"], [10672, "gold"], [10673, "red"]]) {
    const actor = {
      objectId: 1,
      tankId: 10000087,
      externalId: ext,
      buffs: {10: {instanceId: 10, templateId: 361621, casterId: 1, stackCount: 1, receivedAt: 0, durationMs: 3000, expiresAt: 3000}},
      buffPresentation: {nativeOrder: [10]},
    };
    const rows = hudBuffs(actor, scene, {}, {actors: {1: actor}});
    assert.equal(rows.length, 1, `skin ${ext}`);
    assert.equal(rows[0].name, "Bá Vương", `skin ${ext}`);
    assert.equal(rows[0].icon.logical, `duongtien/icon_bavuong_${look}.png`, `skin ${ext}`);
  }
});

test("ult scale helpers match server math for all 4 phases and skin IDs", () => {
  assert.equal(erlangUltScale(0), 1);
  assert.equal(erlangUltScale(1), 1.125);
  assert.equal(erlangUltScale(3), 1.375);
  assert.equal(erlangUltScale(5), 1.625);
  assert.equal(erlangUltScale(6), 1.625);

  // Phases 1 & 2 slashes: 192..312 -> 1..1.625.
  assert.equal(erlangSlashScale({skillId: 361301, startX: 0, startY: 0, x: 100, y: 0}), 1);
  assert.equal(erlangSlashScale({skillId: 361301, startX: 0, startY: 0, x: 192, y: 0}), 1);
  assert.equal(erlangSlashScale({skillId: 361601, startX: 0, startY: 0, x: 240, y: 0}), 240 / 192);
  assert.equal(erlangSlashScale({skillId: 496301, startX: 0, startY: 0, x: 500, y: 0}), 312 / 192);

  // Phase 3 plant spear: cast scales by dist / 400; windup pose (isReady === 1) never scales.
  assert.equal(erlangSlashScale({skillId: 361611, startX: 0, startY: 0, x: 400, y: 0, isReady: 0}), 1);
  assert.equal(erlangSlashScale({skillId: 361611, startX: 0, startY: 0, x: 450, y: 0, isReady: 0}), 1.125);
  assert.equal(erlangSlashScale({skillId: 361611, startX: 0, startY: 0, x: 550, y: 0, isReady: 0}), 1.375);
  assert.equal(erlangSlashScale({skillId: 361611, startX: 0, startY: 0, x: 650, y: 0, isReady: 0}), 1.625);
  assert.equal(erlangSlashScale({skillId: 361611, startX: 0, startY: 0, x: 900, y: 0, isReady: 0}), 1.625);
  assert.equal(erlangSlashScale({skillId: 361611, startX: 0, startY: 0, x: 650, y: 0, isReady: 1}), 1);

  // Phase 4 eye projectile: scales by dist / 600 for all skin IDs.
  for (const id of [361701, 495701, 496701]) {
    assert.equal(erlangEyeScale({templateId: id, startX: 0, startY: 0, destX: 400, destY: 0}), 1);
    assert.equal(erlangEyeScale({templateId: id, startX: 0, startY: 0, destX: 600, destY: 0}), 1);
    assert.equal(erlangEyeScale({templateId: id, startX: 0, startY: 0, destX: 675, destY: 0}), 1.125);
    assert.equal(erlangEyeScale({templateId: id, startX: 0, startY: 0, destX: 825, destY: 0}), 1.375);
    assert.equal(erlangEyeScale({templateId: id, startX: 0, startY: 0, destX: 975, destY: 0}), 1.625);
    assert.equal(erlangEyeScale({templateId: id, startX: 0, startY: 0, destX: 1200, destY: 0}), 1.625);
  }
  assert.equal(erlangEyeScale({templateId: 361100, startX: 0, startY: 0, destX: 975, destY: 0}), 1);

  // Aim range helper counts enemy tanks and robots with own mark, ignoring crates/allies/other casters/expired/dead.
  const self = {objectId: 1, camp: 1};
  const mark = (casterId, templateId = 361403, expiresAt = 5000) => ({1: {templateId, casterId, expiresAt}});
  const state = {
    actors: {
      1: self,
      2: {objectId: 2, camp: 2, hp: 100, maxHp: 100, buffs: mark(1, 361403)}, // enemy tank, own mark
      3: {objectId: 3, camp: 2, hp: 100, maxHp: 100, buffs: mark(1, 495403)}, // enemy tank, skin mark
      4: {objectId: 4, camp: 2, hp: 100, maxHp: 100, buffs: mark(99, 361403)}, // other caster's mark
      5: {objectId: 5, camp: 2, hp: 0, maxHp: 100, buffs: mark(1, 361403)}, // dead enemy
      6: {objectId: 6, camp: 2, hp: 100, maxHp: 100, buffs: mark(1, 361403, 500)}, // expired mark
      7: {objectId: 7, camp: 1, hp: 100, maxHp: 100, buffs: mark(1, 361403)}, // ally
    },
    objects: {
      r1: {objectId: (5 << 26) | 1, camp: 2, hp: 100, maxHp: 100, buffs: mark(1, 496403)}, // enemy robot
      b1: {objectId: (3 << 26) | 1, camp: 0, hp: 100, maxHp: 100, buffs: mark(1, 361403)}, // barrel
    },
  };
  assert.equal(erlangMarkedCount(state, self, 1000), 3);
  assert.equal(erlangSkillRange(state, self, scene.skills[361301], 1000).iRange, 264);
  assert.equal(erlangSkillRange(state, self, scene.skills[496601], 1000).iSelectRange, 264);
  assert.equal(erlangSkillRange(state, self, scene.skills[361611], 1000).iRange, 550);
  assert.equal(erlangSkillRange(state, self, scene.skills[495701], 1000).iRange, 825);
  assert.equal(erlangSkillRange(state, {objectId: 1, camp: 1}, scene.skills[361611], 1000).iSelectRange, 550);

  // Every client bundle imports the exact same duong_tien.js version.
  const versions = ["ui_asset_registry-934f8b9bc9f2.js", "battle_view-a83da8382125.js", "visual_fixes-xa463159c3ad.js"]
    .flatMap(name => [...read("client/dist/bundles/" + name).toString().matchAll(/duong_tien\.js\?v=(\w+)/g)].map(m => m[1]));
  assert.equal(versions.length, 3);
  assert.equal(new Set(versions).size, 1);
  assert.match(read("client/dist/bundles/battle_view-a83da8382125.js").toString(), /erlangEyeScale\(s\)/);
  assert.match(read("client/dist/bundles/visual_fixes-xa463159c3ad.js").toString(), /erlangSkillRange\(/);
});

test("death recap uses HUD icons for enemy casts and copied skills", () => {
  for (const [ext, look] of Object.entries(LOOKS)) {
    for (const actor of [
      {tankId: 10000087, externalId: Number(ext)},
      {tankId: 10000055, bbCopySkins: {10000087: Number(ext)}},
    ]) {
      assert.ok(battleInsightIcon(scene, hud, actor, 361611).includes(`duongtien/icon_plant_${look}.`));
    }
  }
  assert.equal(battleInsightIcon(scene, hud, {tankId: 10000067}, 342301), hud.skills[342301].asset.url);
  // A skin with its own row for the skill shows that picture, not the basic one.
  const worn = battleInsightIcon(scene, hud, {tankId: 10000003, externalId: 10715}, 301201);
  assert.equal(worn, hud.skills[404201].asset.url);
  assert.notEqual(worn, battleInsightIcon(scene, hud, {tankId: 10000003}, 301201));
});

test("HUD Space button shows the right icon for every phase and skin", () => {
  for (const [ext, look] of [[691, "base"], [10672, "gold"], [10673, "red"]]) {
    const actor = {objectId: 1, tankId: 10000087, externalId: ext, buffs: {}, lifeEpoch: 0};
    const state = {
      clock: {serverTimeMs: "0", receivedAt: 0},
      selfObjectId: 1,
      actors: {1: actor},
      skills: {1: {2: {slot: 2, skillId: 361611, count: -1, endTime: "0", nextChargeTime: "0"}}},
    };
    const space = hudButtons(state, scene, hud, 0, null, null)[2];
    assert.ok(space.icon.url.includes(`duongtien/icon_plant_${look}.`), `skin ${ext}`);
    assert.equal(erlangLook(actor), look);
  }
  assert.equal(erlangPlantIcon(hud, {tankId: 10000055, bbCopySkins: {10000087: 10672}}, 361611).logical, "duongtien/icon_plant_gold.png");
});

test("Vietnamese descriptions match the new R and 4-phase Ulti numbers", () => {
  for (const id of [361401, 495401, 496401]) {
    const desc = scene.skills[id].szDesc;
    for (const part of ["192", "60%", "0,4 giây", "260", "76%", "7 giây", "45%", "1,5%", "10%", "30%", "20%", "Hồi chiêu: 6 giây"]) {
      assert.ok(desc.includes(part), `${id}: missing ${part}`);
    }
    assert.doesNotMatch(desc, /[\u4e00-\u9fff]/);
  }
  for (const id of [361301, 495301, 496301]) {
    const desc = scene.skills[id].szDesc;
    for (const part of ["180°", "200%", "360°", "312", "60°", "15 giây", "+12,5%", "+62,5%", "robot", "400–650", "600–975"]) assert.ok(desc.includes(part), `${id}: missing ${part}`);
    assert.doesNotMatch(desc, /[\u4e00-\u9fff]/);
  }
  for (const id of [361601, 495601, 496601]) {
    assert.ok(scene.skills[id].szDesc.includes("360°"));
    assert.ok(scene.skills[id].szDesc.includes("robot"));
    assert.doesNotMatch(scene.skills[id].szDesc, /[\u4e00-\u9fff]/);
  }
  for (const part of ["0,3 giây", "400", "650", "60°", "150%", "0,8 giây", "5 giây", "robot"]) {
    assert.ok(scene.skills[361611].szDesc.includes(part), `361611: missing ${part}`);
  }
  assert.ok(garage.skills["361611:1"].description.includes("Cắm Thương") || garage.skills["361611:1"].description.includes("CẮM THƯƠNG"));
  for (const id of [361701, 495701, 496701]) {
    const desc = scene.skills[id].szDesc;
    for (const part of ["600", "975", "1,5", "200%", "75%", "không đuổi", "+12,5%", "+62,5%", "robot"]) assert.ok(desc.includes(part), `${id}: missing ${part}`);
    assert.doesNotMatch(desc, /[\u4e00-\u9fff]/);
  }
  // Existing Ma Vương E untouched.
  assert.equal(scene.skills[496201].szName, "Ma Thương Xuất Kích");
});

test("the client lets the player press every phase in every skin", () => {
  for (const skillId of [361401, 361301, 361601, 361611, 361701, 495401, 495301, 495601, 495701, 496401, 496301, 496601, 496701]) {
    assert.ok(castMode(scene.skills[skillId], skillId), `skill ${skillId} is refused`);
  }
  assert.equal(castMode(scene.skills[361611], 361611), "point");
});
