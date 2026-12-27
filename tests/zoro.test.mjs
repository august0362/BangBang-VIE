import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import {
  ART,
  E2_SCALE,
  E2_SKILL,
  KIEM_Y_BUFF,
  KNOCKUP_BUFF,
  SAT_KIEM_BUFF,
  SPACE_MAX_SKILL,
  TAM_KIEM_BUFF,
  TAM_KIEM_SKILL,
  drawZoroBlade,
  drawZoroReady,
  zoroBladeLayer,
  zoroBladeMatrix,
  zoroBulletFx,
  zoroFireFx,
  zoroFireScale,
  zoroLook,
  zoroProjectileScale,
  zoroReadyFrame,
  zoroScar,
  zoroSkillFx,
  zoroSkillIcon,
  zoroSkillRange,
  zoroSkillScale,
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

const LOOKS = {593: "base", 595: "base", 10641: "ghost", 10642: "hawk"};

test("all 42 PNG assets match ART table dimensions, byte lengths and sha256", () => {
  assert.equal(Object.keys(ART).length, 14);
  assert.equal(ART.wave.scale, 1 / 1.6);
  for (const look of ["base", "ghost", "hawk"]) {
    for (const [prefix, spec] of Object.entries(ART)) {
      const logical = `zoro/${prefix}_${look}.png`;
      const asset = scene.assets[logical];
      assert.ok(asset, logical);
      const bytes = read("client/dist/bb_icons/" + logical);
      assert.equal(bytes.length, asset.bytes, logical);
      assert.equal(createHash("sha256").update(bytes).digest("hex"), asset.sha256, logical);
      const rows = Math.ceil(spec.count / spec.cols);
      assert.deepEqual([bytes.readUInt32BE(16), bytes.readUInt32BE(20)], [spec.w * spec.cols, spec.h * rows], logical);
    }
  }
});

test("each skin manifest preloads only its own 14 PNGs and the two shared sounds", () => {
  const tank = scene.dependencyManifests.tanks[10000077];
  for (const [ext, look] of Object.entries(LOOKS)) {
    const manifest = tank.baseByExternal[ext] ?? tank.skins[ext];
    const own = manifest.logicalResources.filter(r => /^zoro\/.*png$/.test(r)).sort();
    assert.deepEqual(manifest.logicalResources.filter(r => /^zoro\/.*(wav|mp3)$/.test(r)).sort(),
      ["zoro/tamkiem_hit.mp3", "zoro/tamkiem_launch.wav"]);
    const expected = Object.keys(ART).map(p => `zoro/${p}_${look}.png`).sort();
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
    assert.equal(scene.skills[id].iCoolTime, 7000);
    assert.equal(scene.skills[id].iStackCoolTime, 400);
    assert.equal(zoroBulletFx(scene.exhibits[57031], {externalId: look === "base" ? 593 : look === "ghost" ? 10641 : 10642}).logical,
      `zoro/wave_${look}.png`);
  }
  const waveSeq = sequence(battle, scene.exhibits[57031].resources.szBulletImage, {kind: "bullet", exhibit: scene.exhibits[57031]});
  assert.equal(waveSeq.frames.length, 6);
  assert.ok(Math.abs(waveSeq.frames[0].drawWidth - 348 / 1.6) < 1e-9);
});

test("E2 (0.65x) and Tam Kiem use blade, scar, launch and impact per skin including Kakashi copy", () => {
  const ghostKakashi = {tankId: 10000055, bbCopySkins: {10000077: 10641}};
  assert.equal(zoroLook(ghostKakashi), "ghost");
  assert.equal(zoroBulletFx(scene.exhibits[579321], ghostKakashi).logical, "zoro/blade_m_ghost.png");
  assert.equal(zoroFireFx(scene.exhibits[579321], ghostKakashi, {templateId: TAM_KIEM_SKILL, startX: 0, startY: 0, destX: 650, destY: 0}).logical, "zoro/scar_ghost.png");
  assert.equal(zoroSkillFx(scene.exhibits[579322], {targetId: 0}, ghostKakashi).logical, "zoro/launch_ghost.png");
  assert.equal(zoroSkillFx(scene.exhibits[579322], {targetId: 2}, ghostKakashi).logical, "zoro/impact_ghost.png");
  assert.equal(zoroFireScale({templateId: E2_SKILL, startX: 0, startY: 0, destX: 450, destY: 0}).scaleX, E2_SCALE);
  assert.equal(zoroSkillScale({skillId: E2_SKILL, startX: 0, startY: 0, x: 450, y: 0, targetId: 0}, {}), E2_SCALE);
  assert.equal(zoroSkillRange({}, {buffs: {1: {templateId: KIEM_Y_BUFF, stackCount: 20}}}, scene.skills[E2_SKILL]).iRange, 675);
  assert.equal(zoroSkillRange({}, {buffs: {1: {templateId: KIEM_Y_BUFF, stackCount: 20}}}, scene.skills[351301]).iRange, 780);
  assert.equal(castMode(scene.skills[E2_SKILL], E2_SKILL), "point");
  assert.equal(castMode(scene.skills[TAM_KIEM_SKILL], TAM_KIEM_SKILL), "point");
});

test("the ground scar ends at the blade's foot during the whole flight, then fades", () => {
  // 650 at 500/s for Tam Kiem; 450 to 675 at 600/s for E2.
  for (const flightMs of [1300, 750, 1125]) {
    const {frames, timing} = zoroScar("hawk", flightMs).derived;
    const index = f => f.sy / ART.scar.h * ART.scar.cols + f.sx / ART.scar.w;
    const at = ms => index(frames[Math.floor(ms / (timing.nominalTickMs * timing.ticksPerFrame) + 1e-6)]);
    assert.ok(Math.abs(at(flightMs / 2) - 12) <= 1.5, `half way ${at(flightMs / 2)}`);
    assert.ok(Math.abs(at(flightMs) - 24) <= 1, `end ${at(flightMs)}`);
    assert.equal(index(frames.at(-1)), ART.scar.count - 1);
    assert.ok(Math.abs(frames.length / 60 * 1000 - flightMs - 667) < 60);
  }
});

test("Tam Kiem blades: left, middle, right sheets, upright in every direction, foot on the bullet", () => {
  assert.equal(zoroBladeLayer({templateId: TAM_KIEM_SKILL}), "above-actors");
  assert.equal(zoroBladeLayer({templateId: 351301}), null);
  const drawn = [];
  const view = {drawFrame: (...args) => { drawn.push(args); return true; }};
  const shot = (bulletId, deg) => ({bulletId, objectId: 7, templateId: TAM_KIEM_SKILL, startedAt: 100, startX: 0, startY: 0,
    destX: 650 * Math.cos(deg * Math.PI / 180), destY: 650 * Math.sin(deg * Math.PI / 180)});
  const shots = [shot(3, -20), shot(4, 0), shot(5, 20)];
  const state = {actors: {7: {externalId: 10642}}, projectiles: Object.fromEntries(shots.map(s => [s.bulletId, s]))};
  for (const s of shots) assert.equal(drawZoroBlade(view, state, s, {x: s.destX / 2, y: s.destY / 2}), true);
  assert.deepEqual(drawn.map(a => a[0].logical), ["l", "m", "r"].map(k => `zoro/blade_${k}_hawk.png`));
  assert.equal(drawn[1][2], 325);
  assert.equal(drawn[1][1].sx / ART.blade_m.w + drawn[1][1].sy / ART.blade_m.h * ART.blade_m.cols, 14);
  // One of them gone: the others keep their own sheet.
  delete state.projectiles[3];
  drawZoroBlade(view, state, shots[1], {x: 0, y: 0});
  assert.equal(drawn.at(-1)[0].logical, "zoro/blade_m_hawk.png");
  assert.equal(drawZoroBlade(view, state, {templateId: 351301}, {x: 0, y: 0}), false);
  for (let deg = 0; deg < 360; deg += 15) {
    const angle = deg * Math.PI / 180, m = zoroBladeMatrix(angle, -29.25827408, 1);
    assert.deepEqual([m.c, m.d], [0, 1]);  // up in the sheet is up on the screen
    const ref = -29.25827408 * Math.PI / 180;
    // A step along the sheet's flight direction lands on the real one (thickened when it is nearly vertical).
    const x = m.a * Math.cos(ref), y = m.b * Math.cos(ref) + Math.sin(ref);
    assert.ok(Math.abs(y - Math.sin(angle)) < 1e-9 && Math.abs(Math.abs(x) - Math.max(0.14, Math.abs(Math.cos(angle)))) < 1e-9);
  }
});

test("Tam Kiem buff 351433 fades in a looping haki aura under the body that never turns", () => {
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
  assert.equal(scene.buffs[KNOCKUP_BUFF].iPersistTime, 800);
});

test("Kiem Y and Sat Kiem buffs show skin icons with stack counts, and E/Space swap icons", () => {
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
          1: {slot: 1, skillId: E2_SKILL, count: -1, endTime: "0", nextChargeTime: "3000"},
          2: {slot: 2, skillId: TAM_KIEM_SKILL, count: -1, endTime: "0", nextChargeTime: "0"},
        },
      },
    };
    const buttons = hudButtons(state, scene, hud, 0, null, null);
    assert.ok(buttons[1].icon.url.includes(`zoro/icon_e2_${look}.png`));
    assert.ok(buttons[2].icon.url.includes(`zoro/icon_tamkiem_${look}.png`));
    assert.equal(zoroSkillIcon(hud, actor, E2_SKILL).logical, `zoro/icon_e2_${look}.png`);
    assert.equal(zoroSkillIcon(hud, actor, TAM_KIEM_SKILL).logical, `zoro/icon_tamkiem_${look}.png`);
  }
});

test("Space button swaps to the maximum icon, range and text when the server sends 351322", () => {
  for (const [id, ext, look] of [[351301, 593, "base"], [467301, 10641, "ghost"], [468301, 10642, "hawk"]]) {
    for (const [skillId, icon] of [[id, "space"], [SPACE_MAX_SKILL, "spacemax"]]) {
      const actor = {objectId: 1, tankId: 10000077, externalId: ext, lifeEpoch: 0, buffs: {}};
      const state = {clock: {serverTimeMs: "0", receivedAt: 0}, selfObjectId: 1, actors: {1: actor},
        skills: {1: {2: {slot: 2, skillId, count: 2, endTime: "0", nextChargeTime: "0"}}}};
      const button = hudButtons(state, scene, hud, 0, null, null)[2];
      assert.ok(button.icon.url.includes(`zoro/icon_${icon}_${look}.png`), `${skillId} ${look}`);
    }
  }
  assert.equal(castMode(scene.skills[SPACE_MAX_SKILL], SPACE_MAX_SKILL), "point");
  assert.equal(scene.skills[SPACE_MAX_SKILL].szDesc, scene.skills[351301].szDesc);
  const range = stackCount => zoroSkillRange({}, {buffs: {1: {templateId: KIEM_Y_BUFF, stackCount}}}, scene.skills[SPACE_MAX_SKILL]).iRange;
  assert.deepEqual([range(0), range(6), range(20)], [660, 696, 780]);
  assert.equal(zoroSkillIcon(hud, {tankId: 10000055, bbCopySkins: {10000077: 593}}, 351301), null);
});

test("Vietnamese descriptions exist for all skills and buffs without leftover Chinese or markup", () => {
  for (const id of [351101, 467101, 468101, 351201, 467201, 468201, 351211, 351301, 467301, 468301, 351321, 351401, 467401, 468401]) {
    const desc = scene.skills[id]?.szDesc;
    assert.ok(desc && desc.includes("◆"), `missing description for ${id}`);
    assert.doesNotMatch(desc, /[\u4e00-\u9fff]/, `Chinese left in ${id}`);
  }
  for (const id of [KIEM_Y_BUFF, SAT_KIEM_BUFF, TAM_KIEM_BUFF]) {
    const desc = scene.buffs[id]?.szBuffDesc;
    assert.ok(desc, `missing buff desc ${id}`);
    assert.doesNotMatch(desc, /#COLOR_|_END#|#ENTER#/, `markup leaked in buff ${id}`);
  }
  assert.ok(garage.skills["351211:1"]);
  assert.ok(garage.skills["351321:1"]);
});

test("all three client bundles import the exact same zoro.js version", () => {
  const versions = ["ui_asset_registry-934f8b9bc9f2.js", "battle_view-a83da8382125.js", "visual_fixes-xa463159c3ad.js"]
    .flatMap(name => [...read("client/dist/bundles/" + name).toString().matchAll(/zoro\.js\?v=(\w+)/g)].map(m => m[1]));
  assert.equal(versions.length, 3);
  assert.equal(new Set(versions).size, 1);
  assert.match(read("client/dist/index.html").toString(), /ui_asset_registry-934f8b9bc9f2\.js\?v=hud-58/);
  assert.match(read("client/dist/index.html").toString(), /battle_view-a83da8382125\.js\?v=hud-28/);
  assert.match(read("client/dist/index.html").toString(), /visual_fixes-xa463159c3ad\.js\?v=cast-19/);
});
