import { artBytes, pictureSize } from "./art_file.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import {
  ART,
  KIEM_Y_BUFF,
  KNOCKUP_BUFF,
  SAT_KIEM_BUFF,
  SPACE_MAX_SKILL,
  TAM_KIEM_BUFF,
  TAM_KIEM_SKILL,
  drawZoroBlade,
  drawZoroReady,
  zoroBladeLayer,
  zoroBulletFx,
  zoroFireFx,
  zoroLook,
  zoroProjectileScale,
  zoroReadyFrame,
  zoroSkillFx,
  zoroSkillIcon,
  zoroSkillRange,
} from "../client/dist/bundles/zoro.js";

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
const temp = mkdtempSync(join(tmpdir(), "zoro-rework-"));
const copy = join(temp, "registry.mjs");
writeFileSync(copy, readFileSync(registry, "utf8")
  .replace(/((?:from|import)\s*)"(\.\.?\/[^"]+)"/g, (_, head, path) => head + JSON.stringify(new URL(path, registry).href))
  + "\nexport {X0 as hudButtons, Js as sequence, Fu as castMode, q0 as hudBuffs};");
const {M: Battle, be: Lobby, hudButtons, sequence, castMode, hudBuffs} = await import(pathToFileURL(copy));
rmSync(temp, {recursive: true, force: true});

const lobby = new Lobby();
await lobby.load();
const battle = new Battle();
const hud = await battle.loadRoboCatalog(), scene = await battle.loadCatalog();
const garage = lobby.garage;

const LOOKS = {593: "base", 594: "base", 595: "base", 10641: "ghost", 10642: "hawk"};

const packed = ART;

test("all active Zoro PNGs match dimensions, byte lengths and sha256", () => {
  assert.equal(Object.keys(ART).length, 9);
  assert.equal(ART.wave.scale, 1 / 1.6);
  for (const look of ["base", "ghost", "hawk"]) {
    for (const [prefix, spec] of Object.entries(packed)) {
      const logical = `zoro/${prefix}_${look}.png`;
      const asset = scene.assets[logical];
      assert.ok(asset, logical);
      const bytes = artBytes(asset);
      assert.equal(bytes.length, asset.bytes, logical);
      assert.equal(createHash("sha256").update(bytes).digest("hex"), asset.sha256, logical);
      const rows = Math.ceil(spec.count / spec.cols);
      assert.deepEqual(pictureSize(bytes), [spec.w * spec.cols, spec.h * rows], logical);
    }
  }
});

test("each skin manifest preloads only its own 9 active PNGs and the shared hit sound", () => {
  const tank = scene.dependencyManifests.tanks[10000077];
  for (const [ext, look] of Object.entries(LOOKS)) {
    const manifest = tank.baseByExternal[ext] ?? tank.skins[ext];
    const own = manifest.logicalResources.filter(r => /^zoro\/.*png$/.test(r)).sort();
    assert.deepEqual(manifest.logicalResources.filter(r => /^zoro\/.*(wav|mp3)$/.test(r)).sort(),
      ["zoro/tamkiem_hit.mp3"]);
    const expected = Object.keys(packed).map(p => `zoro/${p}_${look}.png`).sort();
    assert.deepEqual(own, expected, `skin ${ext}`);
  }
});

test("wave scale matches server size even near or past map edges", () => {
  // Size 1.0 (dist 480), 1.3 (570), 1.6 (660), 2.0 (780), unclipped past edge (negative destX)
  for (const [id, look] of [[351301, "base"], [467301, "ghost"], [468301, "hawk"]]) {
    assert.equal(zoroProjectileScale({templateId: id, startX: 0, startY: 0, destX: 480, destY: 0}), 1);
    assert.ok(Math.abs(zoroProjectileScale({templateId: id, startX: 0, startY: 0, destX: 570, destY: 0}) - 1.3) < 1e-9);
    assert.ok(Math.abs(zoroProjectileScale({templateId: id, startX: 0, startY: 0, destX: 660, destY: 0}) - 1.6) < 1e-9);
    assert.equal(zoroProjectileScale({templateId: id, startX: 0, startY: 0, destX: 780, destY: 0}), 2);
    assert.equal(zoroProjectileScale({templateId: id, startX: 100, startY: 0, destX: -680, destY: 0}), 2);
    assert.equal(zoroBulletFx(scene.exhibits[57031], {externalId: look === "base" ? 593 : look === "ghost" ? 10641 : 10642}).logical,
      `zoro/wave_${look}.png`);
  }
  const waveSeq = sequence(battle, scene.exhibits[57031].resources.szBulletImage, {kind: "bullet", exhibit: scene.exhibits[57031]});
  assert.equal(waveSeq.frames.length, 6);
  assert.ok(Math.abs(waveSeq.frames[0].drawWidth - 348 / 1.6) < 1e-9);
});

test("E is a single dash with no recast skill, slot, FX or text on any skin", () => {
  assert.equal(ART.icon_e2, undefined);
  assert.equal(scene.skills[351211], undefined);
  assert.equal(hud.skills[351211], undefined);
  assert.equal(garage.skills["351211:1"], undefined);
  assert.equal(scene.dependencyManifests.runtime.skill[351211], undefined);
  assert.equal(zoroBladeLayer({templateId: 351211}), null);
  for (const id of [579211, 579212]) assert.equal(scene.exhibits[id], undefined);
  for (const id of [351201, 467201, 468201]) {
    const skill = scene.skills[id];
    assert.equal(skill.iCoolTime, 10000);
    assert.match(skill.szDesc, /Lướt.*456.*165,6%/);
    assert.doesNotMatch(skill.szDesc, /LẦN 2|kiếm khí/i);
    assert.equal(zoroSkillRange({}, {buffs: {1: {templateId: KIEM_Y_BUFF, stackCount: 20}}}, skill), skill);
  }
  for (const id of [351101, 467101, 468101]) assert.doesNotMatch(scene.skills[id].szDesc, /E lần 2/i);
});

test("Dai Tram Thien uses one expanding arc, flash and impact per skin including Kakashi copy", () => {
  const ghostKakashi = {tankId: 10000055, bbCopySkins: {10000077: 10641}};
  assert.equal(zoroLook(ghostKakashi), "ghost");
  assert.equal(scene.exhibits[579321].lifecycle.needDirection, false);
  for (const [externalId, ex] of [[593,57031], [10641,57131], [10642,57231]]) {
    const swing = scene.exhibits[ex].resources.szFireEffectSwf;
    assert.ok(swing?.logical);
    assert.equal(zoroFireFx(scene.exhibits[579321], {externalId}), swing);
  }
  assert.equal(zoroBulletFx(scene.exhibits[579321], ghostKakashi).logical, "zoro/dai_tram_ghost.png");
  assert.equal(zoroFireFx(scene.exhibits[579321], ghostKakashi), scene.exhibits[57131].resources.szFireEffectSwf);
  assert.equal(zoroSkillFx(scene.exhibits[579322], {targetId: 0}, ghostKakashi), null);
  assert.equal(zoroSkillFx(scene.exhibits[579322], {targetId: 2}, ghostKakashi).logical, "zoro/impact_ghost.png");
  assert.equal(zoroSkillRange({}, {buffs: {1: {templateId: KIEM_Y_BUFF, stackCount: 20}}}, scene.skills[351301]).iRange, 780);
  assert.equal(castMode(scene.skills[TAM_KIEM_SKILL], TAM_KIEM_SKILL), "point");
});

test("Dai Tram Thien uses Space speed and its six-frame animation clock", () => {
  const skill = scene.skills[TAM_KIEM_SKILL];
  assert.equal(skill.iFlyRange, 960);
  assert.equal(skill.iFlyRange * 1000 / skill.iLifeTime, 800);
  assert.equal(ART.dai_tram.count, ART.wave.count);
  assert.equal(ART.dai_tram.fps, ART.wave.fps);
  const shot = {templateId: TAM_KIEM_SKILL, startedAt: 800, objectId: 7,
    startX: 0, startY: 0, destX: 960, destY: 0};
  const state = {actors: {7: {tankId: 10000055, bbCopySkins: {10000077: 10642}}}};
  assert.deepEqual(ART.dai_tram.anchor, [200, 128]);
  const frames = [];
  const view = {drawFrame(asset, frame, x, y, angle, alpha, m) {
    assert.equal(asset.logical, "zoro/dai_tram_hawk.png");
    assert.equal(m.a, 1.6);
    assert.equal(m.d, 1.6);
    frames.push(frame.sourceFrame);
  }};
  for (let i = 0; i < 9; ++i) {
    drawZoroBlade(view, state, shot, {x: 480, y: 0}, 800 + Math.ceil(i * 1000 / 24));
  }
  assert.deepEqual(frames, [1, 2, 3, 4, 5, 6, 1, 2, 3]);
});

test("Dai Tram Thien grows continuously inside the 60 degree reticle in every direction", () => {
  assert.equal(scene.skills[TAM_KIEM_SKILL].szName, "Đại Trảm Thiên");
  assert.match(scene.skills[TAM_KIEM_SKILL].szDesc, /60°/);
  assert.equal(scene.skills[TAM_KIEM_SKILL].iSRangeType, 2);
  assert.equal(scene.skills[TAM_KIEM_SKILL].iSRangeParam, 60);
  assert.equal(scene.skills[TAM_KIEM_SKILL].sectorAtHullCenter, true);
  assert.equal(zoroBladeLayer({templateId: TAM_KIEM_SKILL}), "above-actors");
  assert.equal(zoroBladeLayer({templateId: 351301}), null);
  const drawn = [];
  const view = {drawFrame: (...args) => drawn.push(args)};
  for (const [skin, look] of Object.entries(LOOKS)) {
    const state = {actors: {7: {externalId: Number(skin)}}};
    for (let deg = 0; deg < 360; deg += 15) {
      const a = deg * Math.PI / 180, x = Math.cos(a), y = Math.sin(a);
      const shot = {objectId: 7, templateId: TAM_KIEM_SKILL, startedAt: 1300, startX: 37, startY: 56,
        destX: 37 + 960 * x, destY: 56 + 960 * y};
      for (const r of [45, 185, 329, 560, 640, 920, 955]) {
        const pos = {x: 37 + r*x, y: 56 + r*y};
        assert.equal(drawZoroBlade(view, state, shot, pos, 1300 + r * 1.25), true);
        const [asset, frame, px, py, angle, alpha, m] = drawn.pop();
        assert.equal(asset.logical, "zoro/dai_tram_" + look + ".png");
        assert.equal(frame.sourceFrame, 1 + Math.floor(24 * r / 800) % 6);
        assert.deepEqual([px, py], [pos.x, pos.y]);
        assert.ok(Math.abs(Math.sin(angle) - x) + Math.abs(-Math.cos(angle) - y) < 1e-8);
        assert.ok(alpha > 0 && alpha <= 1);
        assert.ok(m.a === m.d && Math.abs(300 * m.a - r) < 1e-7);
      }
    }
  }
  assert.equal(drawZoroBlade(view, {}, {templateId: 351301}, {x: 0, y: 0}), false);
});

test("Dai Tram Thien buff 351433 fades in a looping haki aura under the body that never turns", () => {
  const loopMs = (ART.ready.count * 1000) / ART.ready.fps;
  assert.deepEqual(zoroReadyFrame(0), {index: 0, alpha: 0});
  assert.deepEqual(zoroReadyFrame(loopMs - 1), {index: ART.ready.count - 1, alpha: 1});
  assert.deepEqual(zoroReadyFrame(loopMs), {index: 0, alpha: 1});

  const calls = [];
  // Same contract as battle_view: the frame must exist on the sequence itself, with its sheet.
  const fakeView = {drawSequence: (...args) => { assert.ok(args[0].frames[args[1]].w > 0); assert.ok(args[0].asset.url); calls.push(args); return true; }};
  for (const [externalId, look] of [[593, "base"], [10641, "ghost"], [10642, "hawk"]]) {
    drawZoroReady(fakeView, {externalId, dead: false, removed: false}, {receivedAt: 100}, {x: 10, y: 20}, 1100, 0.9);
    const [seq, index, x, y, angle, opacity] = calls.pop();
    assert.equal(seq.asset.logical, `zoro/ready_${look}.png`);
    assert.deepEqual([index, x, y, angle, opacity], [14, 10, 20, 0, 0.9]);
  }
  assert.equal(drawZoroReady(fakeView, {externalId: 593, dead: true}, {receivedAt: 100}, {x: 0, y: 0}, 1100), false);
  assert.equal(scene.buffs[TAM_KIEM_BUFF].iBuffLayer, 1);
  assert.equal(scene.buffs[TAM_KIEM_BUFF].nFollowType, 1);
  assert.equal(scene.buffs[KNOCKUP_BUFF].iPersistTime, 1000);
});

test("Sword waves slow for one second, after knockup for Dai Tram Thien", () => {
  for (const id of [351303, 467303, 468303]) {
    const slow = scene.buffs[id];
    assert.equal(slow.iPersistTime, 1000);
    assert.equal(slow.fEffectValA, -.75);
    assert.ok(!slow.fTimeEffectValA);
    assert.match(slow.szBuffDesc, /75%.*1 giây/);
  }
  for (const id of [351301, 467301, 468301, 351322]) {
    assert.match(scene.skills[id].szDesc, /chậm.*75%.*1 giây/i);
  }
  for (const desc of [scene.skills[TAM_KIEM_SKILL].szDesc, garage.skills["351321:1"].description,
                      scene.buffs[TAM_KIEM_BUFF].szBuffDesc, scene.buffs[KNOCKUP_BUFF].szBuffDesc]) {
    assert.match(desc, /hất tung.*1 giây.*chậm.*75%.*1 giây/i);
  }
});

test("Kiem Y and Sat Kiem buffs show skin icons with stack counts, and only Space swaps icons", () => {
  for (const [ext, look] of [[593, "base"], [10641, "ghost"], [10642, "hawk"]]) {
    const actor = {
      objectId: 1, tankId: 10000077, externalId: ext, lifeEpoch: 0,
      buffs: {
        1: {instanceId: 1, templateId: KIEM_Y_BUFF, casterId: 1, stackCount: 12, receivedAt: 0, durationMs: 12000, expiresAt: 12000},
        2: {instanceId: 2, templateId: SAT_KIEM_BUFF, casterId: 1, stackCount: 5, receivedAt: 0, durationMs: 15000, expiresAt: 15000},
      },
      buffPresentation: {nativeOrder: [1, 2]},
    };
    const rows = hudBuffs(actor, scene, {}, {actors: {1: actor}});
    assert.equal(rows.length, 2);
    assert.equal(rows[0].icon.logical, `zoro/icon_kiemy_${look}.png`);
    assert.equal(rows[0].stackText, "12");
    assert.equal(rows[1].icon.logical, `zoro/icon_satkiem_${look}.png`);
    assert.equal(rows[1].stackText, "5");

    const state = {
      clock: {serverTimeMs: "0", receivedAt: 0},
      selfObjectId: 1,
      actors: {1: actor},
      skills: {
        1: {
          1: {slot: 1, skillId: 351201, count: -1, endTime: "10000", nextChargeTime: "0"},
          2: {slot: 2, skillId: TAM_KIEM_SKILL, count: -1, endTime: "0", nextChargeTime: "0"},
        },
      },
    };
    const buttons = hudButtons(state, scene, hud, 0, null, null);
    assert.ok(buttons[1].icon && !buttons[1].icon.url.includes("icon_e2"));
    assert.ok(buttons[2].icon.url.includes(`zoro/icon_tamkiem_${look}.`));
    assert.equal(zoroSkillIcon(hud, actor, 351201), null);
    assert.equal(zoroSkillIcon(hud, actor, TAM_KIEM_SKILL).logical, `zoro/icon_tamkiem_${look}.png`);
  }
});

test("Stored Zoro slashes stay ready during a 6.5 s recharge, including the max slash", () => {
  for (const skillId of [351301, 467301, 468301, SPACE_MAX_SKILL]) {
    assert.equal(scene.skills[skillId].iCoolTime, 6500);
    assert.equal(scene.skills[skillId].iStackCoolTime, 0);
    assert.match(scene.skills[skillId].szDesc, /6,5 giây/);
    if (skillId !== SPACE_MAX_SKILL) assert.equal(garage.skills[skillId + ":1"].cooldownMs, 6500);
    const actor = {objectId: 1, tankId: 10000077, externalId: 593, lifeEpoch: 0, buffs: {}};
    for (const count of [2, 1, 0]) {
      const state = {clock: {serverTimeMs: "1000", receivedAt: 0}, selfObjectId: 1, actors: {1: actor},
        skills: {1: {2: {slot: 2, skillId, count, endTime: "0", nextChargeTime: "7500"}}}};
      const button = hudButtons(state, scene, hud, 0, null, null)[2];
      assert.equal(button.skill.ready, count > 0);
      assert.equal(button.skill.remainingMs, count ? 0 : 6500);
    }
  }
});

test("Space button swaps to the maximum icon, range and text when the server sends 351322", () => {
  for (const [id, ext, look] of [[351301, 593, "base"], [467301, 10641, "ghost"], [468301, 10642, "hawk"]]) {
    for (const [skillId, icon] of [[id, "space"], [SPACE_MAX_SKILL, "spacemax"]]) {
      const actor = {objectId: 1, tankId: 10000077, externalId: ext, lifeEpoch: 0, buffs: {}};
      const state = {clock: {serverTimeMs: "0", receivedAt: 0}, selfObjectId: 1, actors: {1: actor},
        skills: {1: {2: {slot: 2, skillId, count: 2, endTime: "0", nextChargeTime: "0"}}}};
      const button = hudButtons(state, scene, hud, 0, null, null)[2];
      assert.ok(button.icon.url.includes(`zoro/icon_${icon}_${look}.`), `${skillId} ${look}`);
    }
  }
  assert.equal(castMode(scene.skills[SPACE_MAX_SKILL], SPACE_MAX_SKILL), "point");
  assert.equal(scene.skills[SPACE_MAX_SKILL].szDesc, scene.skills[351301].szDesc);
  const range = stackCount => zoroSkillRange({}, {buffs: {1: {templateId: KIEM_Y_BUFF, stackCount}}}, scene.skills[SPACE_MAX_SKILL]).iRange;
  assert.deepEqual([range(0), range(6), range(20)], [660, 696, 780]);
  assert.equal(zoroSkillIcon(hud, {tankId: 10000055, bbCopySkins: {10000077: 593}}, 351301), null);
});

test("E explains the minimum and per-enemy Kiem Y gain in battle and the garage", () => {
  for (const id of [351201, 467201, 468201]) {
    for (const desc of [scene.skills[id].szDesc, garage.skills[id + ":1"].description]) {
      assert.match(desc, /mỗi địch.*1.*Kiếm Ý/i);
      assert.match(desc, /hụt.*1.*tầng/i);
    }
  }
});

test("Space and R show their own damage falloff on every skin", () => {
  for (const id of [351401, 467401, 468401]) {
    const desc = scene.skills[id].szDesc;
    assert.match(desc, /144%.*60%/);
    assert.doesNotMatch(desc, /150%/);
    assert.match(garage.skills[id + ":1"].description, /144%.*60%/);
  }
  for (const id of [351301, 467301, 468301, 351322]) {
    assert.match(scene.skills[id].szDesc, /120%.*50%/);
  }
});

test("Dai Tram Thien and Sat Kiem show max Space and max HP damage in the garage and battle", () => {
  for (const desc of [scene.skills[TAM_KIEM_SKILL].szDesc, garage.skills["351321:1"].description]) {
    assert.match(desc, /640%.*120%.*50%/);
    assert.doesNotMatch(desc, /1,2 lần|nhát Space kế tiếp/);
  }
  assert.match(scene.buffs[TAM_KIEM_BUFF].szBuffDesc, /640%/);
  assert.match(scene.buffs[SAT_KIEM_BUFF].szBuffDesc, /2,4%.*máu tối đa.*12%/s);
  for (const id of [351101, 467101, 468101]) {
    assert.match(scene.skills[id].szDesc, /2,4%.*máu tối đa.*12%/s);
  }
});

test("Vietnamese descriptions exist for all skills and buffs without leftover Chinese or markup", () => {
  for (const id of [351101, 467101, 468101, 351201, 467201, 468201, 351301, 467301, 468301, 351321, 351401, 467401, 468401]) {
    const desc = scene.skills[id]?.szDesc;
    assert.ok(desc && desc.includes("◆"), `missing description for ${id}`);
    assert.doesNotMatch(desc, /[\u4e00-\u9fff]/, `Chinese left in ${id}`);
  }
  for (const id of [KIEM_Y_BUFF, SAT_KIEM_BUFF, TAM_KIEM_BUFF]) {
    const desc = scene.buffs[id]?.szBuffDesc;
    assert.ok(desc, `missing buff desc ${id}`);
    assert.doesNotMatch(desc, /#COLOR_|_END#|#ENTER#/, `markup leaked in buff ${id}`);
  }
  assert.ok(garage.skills["351321:1"]);
});

test("all three client bundles import the exact same zoro.js version", () => {
  const versions = ["ui_asset_registry-934f8b9bc9f2.js", "battle_view-a83da8382125.js", "visual_fixes-xa463159c3ad.js"]
    .flatMap(name => [...read("client/dist/bundles/" + name).toString().matchAll(/zoro\.js\?v=(\w+)/g)].map(m => m[1]));
  assert.equal(versions.length, 3);
  assert.equal(new Set(versions).size, 1);
  assert.match(read("client/dist/index.html").toString(), /ui_asset_registry-934f8b9bc9f2\.js\?v=hud-121/);
  assert.match(read("client/dist/index.html").toString(), /battle_view-a83da8382125\.js\?v=hud-51/);
  assert.match(read("client/dist/index.html").toString(), /visual_fixes-xa463159c3ad\.js\?v=cast-36/);
});
