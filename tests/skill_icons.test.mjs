import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { installSkillIcons, passiveSkill } from "../client/dist/bundles/skill_icons.js";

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

// The function that builds the four HUD buttons (X0) is not exported: import a copy that exports it.
const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const registry = new URL("client/dist/" + Object.values(imports).find(p => p.startsWith("./bundles/ui_asset_registry-")).split("?")[0], root);
const temp = mkdtempSync(join(tmpdir(), "skill-icons-"));
const copy = join(temp, "registry.mjs");
writeFileSync(copy, readFileSync(registry, "utf8")
  .replace(/((?:from|import)\s*)"(\.\.?\/[^"]+)"/g, (_, head, path) => head + JSON.stringify(new URL(path, registry).href))
  + "\nexport {X0 as hudButtons};");
const {M: Battle, be: Lobby, hudButtons} = await import(pathToFileURL(copy));
rmSync(temp, {recursive: true, force: true});

// The real loaders: every content-hash guard runs before the icons are filled.
const lobby = new Lobby();
await lobby.load();
const battle = new Battle();
const hud = await battle.loadRoboCatalog(), scene = await battle.loadCatalog();
const garage = lobby.garage, tanks = scene.dependencyManifests.tanks;

const empty = name => /offline_empty_skill\.png/.test(name ?? "offline_empty_skill.png");
const files = new Map();
function onDisk(url) {
  if (!files.has(url)) {
    const path = decodeURIComponent(new URL(url, site).pathname);
    const icons = path.indexOf("/bb_icons/");
    files.set(url, existsSync(new URL(icons < 0 ? "assets" + path : "client/dist" + path.slice(icons), root)));
  }
  return files.get(url);
}
function shown(asset, label) {
  assert.ok(asset?.url && !empty(asset.url) && !empty(asset.logical ?? asset.url), label + ": blank icon");
  assert.ok(!(asset.width <= 1), label + ": 1x1 icon");
  assert.ok(onDisk(asset.url), label + ": missing file " + asset.url);
}

const FIELDS = {nSkill1: 1, nSkill2: 2, nSkill3: 3, nSkill4: 10, nSkill5: 3};
// Every look of every tank: its own skin ids, or the tank's when the skin has none.
const looks = [];
for (const [id, tank] of Object.entries(garage.tanks)) {
  const skins = new Set([...garage.skins.filter(skin => skin.tankId === Number(id)).map(skin => skin.externalId),
    ...Object.keys(tanks[id]?.skins ?? {}).map(Number)]);
  looks.push({tankId: Number(id), externalId: Number(Object.keys(tanks[id]?.baseByExternal ?? {})[0] ?? 0), name: tank.name, skills: tank.skills});
  for (const externalId of skins) {
    const own = garage.skinAttributes[externalId]?.skills ?? {};
    const remap = tanks[id]?.skins?.[externalId]?.presentationRemap?.skill ?? {};
    const skills = Object.fromEntries(Object.entries(tank.skills).map(([field, skill]) => [field, own[field] || remap[skill] || skill]));
    looks.push({tankId: Number(id), externalId, name: tank.name + " / " + externalId, skills});
  }
}
// Skins that are in the tables but not sold, and buttons numbered outside the main blocks.
const extra = Object.values(garage.skinAttributes).flatMap(skin => Object.values(skin.skills)).filter(Boolean);
const forms = [336501, 336601, 336701, 410501, 410601, 410701, 353501, 477501, 478501, 365501, 365601, 603501, 603601,
  1020099, 1040061, 1040071, 1040081, 1040091, 1040101, 1040131, 1040141, 1040151, 1040161, 1040171, 1040181];
const main = new Set([...looks.flatMap(look => Object.values(look.skills)), ...extra].filter(Boolean));
const blocks = new Set([...main].map(id => Math.floor(id / 100)));
const buttons = new Set([...main, ...forms, ...Object.keys(hud.skills).map(Number).filter(id => blocks.has(Math.floor(id / 100)))]);

test("every skill that can sit on a button has a visible icon in battle", () => {
  assert.ok(looks.length > 200 && buttons.size > 1000, `${looks.length} looks, ${buttons.size} skills`);
  for (const id of buttons) shown(hud.skills[id]?.asset, "HUD " + id);
  assert.equal(hud.skills[387231].asset, hud.skills[387201].asset);
  assert.equal(hud.skills[387331].asset, hud.skills[387301].asset);
  assert.equal(hud.skills[609231].asset, hud.skills[609201].asset);
});

test("the four HUD buttons of every tank and skin are drawn with an icon", () => {
  const timer = {count: 1, endTime: "0", nextChargeTime: "0"};
  for (const look of looks) {
    if (!scene.tanks[look.tankId]) continue;
    const skills = {};
    for (const [field, slot] of Object.entries(FIELDS)) if (slot !== 3 && look.skills[field]) skills[slot] = {...timer, slot, skillId: look.skills[field]};
    const actor = {objectId: 1, tankId: look.tankId, externalId: look.externalId, buffs: {}, lifeEpoch: 0};
    const state = {clock: {serverTimeMs: "0", receivedAt: 0}, selfObjectId: 1, actors: {1: actor}, skills: {1: skills}};
    const rows = hudButtons(state, scene, hud, 0, null, null);
    for (const row of rows.slice(0, 3)) shown(row.icon, `${look.name} slot ${row.slot}`);
    assert.equal(rows[0].passive, !look.skills.nSkill4 && !skills[10]);
    if (rows[0].passive) assert.ok(rows[0].tooltip && !rows[0].availability.ready, look.name);
  }
});

test("the passive button of a tank without R follows the skin", () => {
  assert.equal(passiveSkill(scene, {tankId: 10000045, externalId: 0}).skillId, 319101);
  assert.equal(passiveSkill(scene, {tankId: 10000094, externalId: 10689}).skillId, 609101);
  assert.equal(passiveSkill(scene, {tankId: 1}), null);
});

test("garage and tooltips use icons that can be loaded", () => {
  for (const [key, row] of Object.entries(garage.skills)) {
    if (!buttons.has(parseInt(key, 10))) continue;
    assert.ok(!empty(row.icon), "garage " + key);
    shown(lobby.get(row.icon), "garage " + key);
  }
  for (const id of buttons) if (lobby.hud.skills[id]) shown(lobby.hud.skills[id].asset, "menu " + id);
});

test("rows that already have an icon are left alone", () => {
  const before = {hud: json("m7_robo_ui_catalog"), garage: json("m8_garage_catalog")};
  const after = installSkillIcons(structuredClone(before));
  let filled = 0;
  for (const [id, row] of Object.entries(before.hud.skills)) {
    if (empty(row.logical)) filled += !empty(after.hud.skills[id].logical);
    else assert.deepEqual(after.hud.skills[id], row, "HUD " + id);
  }
  for (const [key, row] of Object.entries(before.garage.skills)) {
    if (empty(row.icon)) assert.deepEqual({...after.garage.skills[key], icon: row.icon}, row);
    else assert.deepEqual(after.garage.skills[key], row, "garage " + key);
  }
  assert.ok(filled > 400, String(filled));
  assert.deepEqual(installSkillIcons(structuredClone(after)), after);
});
